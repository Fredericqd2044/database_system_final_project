"""Local M3 refresh candidate. No live database or production model promotion."""
from pathlib import Path
import hashlib
import json
import os
import uuid
from datetime import datetime, timezone

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score, brier_score_loss
from sklearn.model_selection import GroupShuffleSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.impute import SimpleImputer

KEY = ["CustomerID", "ChronicCategory"]
NUM = ["Age", "CountyPrevalencePct", "PriorClaimsSame", "PriorClaimsOther"]
FEATURES = NUM + ["ChronicCategory"]
MODEL_NAME = "claims_risk_LogisticRegression"
SCORE_COLUMNS = ["ScoreDate", "CustomerID", "ChronicCategory", "ModelName",
                 "ModelVersion", "RiskScore", "RiskBand", "SourceAssetID"]


def validated(path, training):
    """Read a curated Part III-compatible feature file; reject bad keys/schema."""
    df = pd.read_csv(path)
    required = KEY + NUM + (["Target"] if training else [])
    if any(c not in df for c in required) or df.empty:
        raise ValueError("Missing feature columns or empty dataset")
    if df[KEY].isna().any().any() or df.duplicated(KEY).any():
        raise ValueError("Missing or duplicate customer-condition key")
    ids = pd.to_numeric(df.CustomerID, errors="raise")
    if not np.isfinite(ids).all() or (ids <= 0).any() or (ids % 1 != 0).any():
        raise ValueError("Invalid CustomerID")
    df["CustomerID"] = ids.astype("int64")
    df["ChronicCategory"] = df.ChronicCategory.astype(str).str.strip()
    if df.ChronicCategory.eq("").any() or df.duplicated(KEY).any():
        raise ValueError("Empty or duplicate condition after normalization")
    for c in NUM:
        df[c] = pd.to_numeric(df[c], errors="raise")
        values = df[c].dropna()
        if not np.isfinite(values).all() or (values < 0).any():
            raise ValueError(f"Invalid numeric feature: {c}")
        if c == "CountyPrevalencePct" and (values > 100).any():
            raise ValueError("Prevalence outside 0-100 percent")
        if training and values.empty:
            raise ValueError(f"Training column entirely missing: {c}")
    if training:
        y = pd.to_numeric(df.Target, errors="raise")
        if y.isna().any() or set(y.unique()) != {0, 1}:
            raise ValueError("Target must contain both 0 and 1")
        df["Target"] = y.astype(int)
    return df.sort_values(KEY).reset_index(drop=True)


def fingerprint(df):
    canonical = df[KEY + NUM + ["Target"]].to_csv(index=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def estimator():
    pre = ColumnTransformer([
        ("numeric", Pipeline([("impute", SimpleImputer(strategy="median")),
                             ("scale", StandardScaler())]), NUM),
        ("condition", OneHotEncoder(handle_unknown="ignore"), ["ChronicCategory"]),
    ])
    return Pipeline([("features", pre),
                     ("classifier", LogisticRegression(max_iter=1000, random_state=42))])


def atomic_json(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, indent=2), encoding="utf-8")
    os.replace(temp, path)


def run_pipeline(training_csv, scoring_csv, artifact_dir, source_asset_id,
                 *, original_model=None, original_version="v1.0", force=False,
                 synthetic_demo=False):
    """Return candidate ODS-shaped rows and audit details; never publish automatically.

    original_model is an optional trusted, Part III-compatible sklearn estimator
    supporting predict_proba on the named input features. Verify the original file's
    format and training-data identity before supplying it.
    """
    if source_asset_id is None and synthetic_demo:
        pass  # Do not falsely attribute reconstructed local data to an ADLS asset.
    elif not isinstance(source_asset_id, int) or source_asset_id < 1:
        raise ValueError("A positive registered SourceAssetID is required")
    root = Path(artifact_dir)
    root.mkdir(parents=True, exist_ok=True)
    state_file = root / "pipeline_state.json"
    train = validated(training_csv, True)
    score = validated(scoring_csv, False)
    fp = fingerprint(train)
    state = json.loads(state_file.read_text()) if state_file.exists() else None
    retrained = False
    if state and not force and state["training_hash"] == fp:
        model = joblib.load(root / state["artifact"])
        reason = "unchanged_training_data"
    elif state is None and original_model is not None and not force:
        model = joblib.load(original_model)  # trusted artifacts only
        artifact = f"m3_import_{uuid.uuid4().hex[:12]}.joblib"
        state = {"training_hash": fp, "artifact": artifact, "version": original_version,
                 "metrics": None}
        reason = "imported_part_III_estimator"
    else:
        split = GroupShuffleSplit(n_splits=1, test_size=.25, random_state=42)
        a, b = next(split.split(train, train.Target, groups=train.CustomerID))
        if train.iloc[a].Target.nunique() != 2 or train.iloc[b].Target.nunique() != 2:
            raise ValueError("Grouped evaluation requires both target classes in both splits")
        model = estimator().fit(train.iloc[a][FEATURES], train.iloc[a].Target)
        prob = model.predict_proba(train.iloc[b][FEATURES])[:, 1]
        metrics = {"auc": float(roc_auc_score(train.iloc[b].Target, prob)),
                   "brier": float(brier_score_loss(train.iloc[b].Target, prob))}
        model = estimator().fit(train[FEATURES], train.Target)
        version = "cand-" + uuid.uuid4().hex[:12]
        state = {"training_hash": fp, "artifact": f"m3_{version}.joblib",
                 "version": version, "metrics": metrics}
        retrained = True
        reason = "forced" if force else "changed_or_initial_training_data"
    if not hasattr(model, "predict_proba") or list(model.classes_) != [0, 1]:
        raise ValueError("Incompatible estimator: expected binary M3 classifier")
    raw = model.predict_proba(score[FEATURES])[:, 1]
    if not np.isfinite(raw).all() or ((raw < 0) | (raw > 1)).any():
        raise ValueError("Invalid model probability")
    q50, q85 = np.quantile(raw, [.50, .85])
    bands = np.where(raw >= q85, "High", np.where(raw >= q50, "Medium", "Low"))
    out = score[KEY].copy()
    out["ScoreDate"] = datetime.now(timezone.utc).date().isoformat()
    out["ModelName"] = MODEL_NAME
    out["ModelVersion"] = state["version"]
    out["RiskScore"] = np.round(raw, 4)
    out["RiskBand"] = bands
    out["SourceAssetID"] = source_asset_id
    out = out[SCORE_COLUMNS]
    # A candidate can be saved locally; approval and SQL publication are separate.
    artifact_path = root / state["artifact"]
    if not artifact_path.exists():
        joblib.dump(model, artifact_path)
    atomic_json(state_file, state)
    out.to_csv(root / "customer_risk_score_m3.csv", index=False)
    return {"scores": out, "retrained": retrained, "reason": reason,
            "model_version": state["version"], "metrics": state["metrics"],
            "training_hash": fp, "quantile_cutoffs": [float(q50), float(q85)]}


def refresh_from_sources(raw_files, feature_builder, training_csv, scoring_csv,
                         artifact_dir, source_asset_id, **options):
    """Local landing-zone adapter. The caller supplies the actual feature builder.

    For cloud storage, first materialize the registered ADLS asset versions. The
    callback must produce validated training and scoring CSV files from sources.
    """
    files = sorted(Path(x) for x in raw_files)
    if not files:
        raise ValueError("At least one registered source file is required")
    manifest = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    root = Path(artifact_dir)
    root.mkdir(parents=True, exist_ok=True)
    source_state = root / "source_manifest.json"
    previous = json.loads(source_state.read_text()) if source_state.exists() else None
    rebuild = (manifest != previous or not Path(training_csv).is_file()
               or not Path(scoring_csv).is_file())
    if rebuild:
        feature_builder(files, Path(training_csv), Path(scoring_csv))
    result = run_pipeline(training_csv, scoring_csv, root, source_asset_id, **options)
    atomic_json(source_state, manifest)
    return {**result, "source_changed": rebuild}
