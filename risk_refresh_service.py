"""Synthetic Part III-style M3 refresh and transaction-scoped ODS publication."""
from pathlib import Path
from datetime import date
from decimal import Decimal
import hashlib
import json
import re
import uuid

import numpy as np
import pandas as pd
from ml_workflow_module import refresh_from_sources

# Exact categories verified in InsuranceODS. These prevalence values are
# synthetic seed parameters, not actual county health measurements.
CATEGORY_BASE = {
    "Cardiovascular disease": 7.0,
    "Chronic respiratory disease": 10.0,
    "Diabetes": 13.0,
    "Tumor": 5.0,
    "Obesity": 32.0,
    "Hyperlipemia": 18.0,
}

PATTERN = re.compile(
    r"Demo customer (?P<CustomerID>\d+) aged (?P<Age>\d+) years; "
    r"condition (?P<ChronicCategory>[^;]+); "
    r"simulated county prevalence (?P<CountyPrevalencePct>\d+\.\d+) percent; "
    r"prior same-condition claims (?P<PriorClaimsSame>\d+); "
    r"prior other-condition claims (?P<PriorClaimsOther>\d+); "
    r"simulated next-year claim (?P<Target>yes|no)\."
)


def generate_notes(path, customer_ids, categories):
    """Generate an independent, explicitly synthetic text corpus."""
    rng = np.random.default_rng(42)
    notes = []
    for customer_id in sorted(customer_ids):
        age = int(rng.integers(22, 82))
        for category in sorted(categories):
            prev = round(float(np.clip(rng.normal(CATEGORY_BASE[category], 2), 0, 100)), 2)
            same = int(rng.poisson(0.8))
            other = int(rng.poisson(1.5))
            logit = -5.0 + 0.035 * age + 0.045 * prev + 0.5 * same + 0.2 * other
            prob = 1 / (1 + np.exp(-logit))
            target = "yes" if rng.random() < prob else "no"
            notes.append(
                f"Demo customer {customer_id} aged {age} years; "
                f"condition {category}; simulated county prevalence {prev:.2f} percent; "
                f"prior same-condition claims {same}; prior other-condition claims {other}; "
                f"simulated next-year claim {target}."
            )
    path.write_text("\n".join(notes) + "\n", encoding="utf-8")


def feature_builder(files, training_csv, scoring_csv):
    """Parse the controlled synthetic narrative format; never parse real PHI."""
    rows = []
    for path in files:
        for line in path.read_text(encoding="utf-8").splitlines():
            match = PATTERN.fullmatch(line)
            if match is None:
                raise ValueError("Unexpected synthetic note format")
            row = match.groupdict()
            row["Target"] = int(row["Target"] == "yes")
            rows.append(row)
    df = pd.DataFrame(rows)
    for col in ("CustomerID", "Age", "PriorClaimsSame", "PriorClaimsOther"):
        df[col] = df[col].astype(int)
    df["CountyPrevalencePct"] = df["CountyPrevalencePct"].astype(float)
    df.to_csv(training_csv, index=False)
    df.drop(columns="Target").to_csv(scoring_csv, index=False)


def correct_first_note(path):
    """Simulate a source correction without adding/removing records or bytes."""
    raw = path.read_text(encoding="utf-8")
    match = re.search(r"prior same-condition claims (\d);", raw)
    if not match:
        raise ValueError("No one-digit claim count to correct")
    old = int(match.group(1))
    new = (old + 1) % 10
    changed = raw[:match.start(1)] + str(new) + raw[match.end(1):]
    assert len(raw.encode("utf-8")) == len(changed.encode("utf-8"))
    path.write_text(changed, encoding="utf-8")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_synthetic_refresh(customer_ids, categories, root=None):
    root = Path(root or Path("q4_demo_runs") / uuid.uuid4().hex[:12])
    root.mkdir(parents=True, exist_ok=False)
    source = root / "synthetic_claim_notes.txt"
    train = root / "customer_features.csv"
    score = root / "scoring_features.csv"
    artifacts = root / "artifacts"
    generate_notes(source, customer_ids, categories)
    before_hash = sha(source)
    def run():
        return refresh_from_sources(
            [source], feature_builder, train, score, artifacts, None,
            synthetic_demo=True
        )
    initial = run()
    repeat = run()
    assert initial["retrained"] and initial["source_changed"]
    assert not repeat["retrained"] and not repeat["source_changed"]
    assert initial["model_version"] == repeat["model_version"]
    correct_first_note(source)
    updated = run()
    assert updated["source_changed"] and updated["retrained"]
    assert updated["model_version"] != initial["model_version"]
    assert updated["training_hash"] != initial["training_hash"]
    assert len(updated["scores"]) == len(customer_ids) * len(categories)
    assert sha(source) != before_hash
    audit = {
        "mode": "RECONSTRUCTED_SYNTHETIC_M3_DEMONSTRATION",
        "source_file": str(source.resolve()),
        "source_sha256_before": before_hash,
        "source_sha256_after": sha(source),
        "initial_model_version": initial["model_version"],
        "unchanged_source_reused_model": True,
        "same_size_source_correction_retrained": True,
        "candidate_model_version": updated["model_version"],
        "validation_metrics": updated["metrics"],
        "scored_rows": len(updated["scores"]),
        "band_counts": updated["scores"]["RiskBand"].value_counts().to_dict(),
        "score_csv": str((artifacts / "customer_risk_score_m3.csv").resolve()),
        "SourceAssetID": None,
        "lineage_note": "Local synthetic source only; no ADLS asset falsely attributed",
    }
    (root / "pipeline_audit.json").write_text(json.dumps(audit, indent=2), encoding="utf-8")
    print("\nM3 SYNTHETIC REFRESH TEST")
    print("Initial training version:", initial["model_version"])
    print("Unchanged source: reused model (PASS)")
    print("Same-size source correction: retrained (PASS)")
    print("Updated candidate version:", updated["model_version"])
    print("Grouped holdout metrics:", updated["metrics"])
    print("Generated score rows:", len(updated["scores"]))
    print("Band counts:", audit["band_counts"])
    print("Local audit:", root / "pipeline_audit.json")
    return updated["scores"], audit


def load_cohort(conn):
    from sqlalchemy import text
    # The existing baseline determines the cohort and category labels only.
    # No real health claims, names, ages or personal identifiers beyond ID are fetched.
    ids = list(conn.execute(text("""
        SELECT DISTINCT CustomerID
        FROM dbo.CUSTOMER_RISK_SCORE
        WHERE ModelName = 'claims_risk_LogisticRegression'
          AND ModelVersion = 'v1.0'
        ORDER BY CustomerID
    """)).scalars())
    cats = list(conn.execute(text("""
        SELECT DISTINCT ChronicCategory
        FROM dbo.CUSTOMER_RISK_SCORE
        WHERE ModelName = 'claims_risk_LogisticRegression'
          AND ModelVersion = 'v1.0'
        ORDER BY ChronicCategory
    """)).scalars())
    if len(ids) != 600 or set(cats) != set(CATEGORY_BASE):
        raise ValueError("Baseline cohort differs from the verified Part III demo")
    return ids, cats


def insert_demo_scores(conn, scores, customer_id):
    """Append six temporary candidate scores, never commit or overwrite history."""
    from sqlalchemy import text
    chosen = scores[scores.CustomerID == int(customer_id)]
    if len(chosen) != 6 or set(chosen.ChronicCategory) != set(CATEGORY_BASE):
        raise ValueError("Expected six scores for selected demo customer")
    if chosen.ModelVersion.nunique() != 1:
        raise ValueError("Expected exactly one candidate version")
    version = str(chosen.ModelVersion.iloc[0])
    if not version.startswith("cand-") or len(version) > 20:
        raise ValueError("Refusing non-candidate model version")
    params = []
    for r in chosen.itertuples(index=False):
        if r.RiskBand not in ("Low", "Medium", "High") or not 0 <= r.RiskScore <= 1:
            raise ValueError("Invalid candidate score")
        params.append({
            "ScoreDate": date.fromisoformat(r.ScoreDate),
            "CustomerID": int(r.CustomerID),
            "ChronicCategory": str(r.ChronicCategory),
            "ModelName": str(r.ModelName),
            "ModelVersion": version,
            "RiskScore": Decimal(str(r.RiskScore)),
            "RiskBand": str(r.RiskBand),
            "SourceAssetID": None,
        })
    conn.execute(text("""
        INSERT INTO dbo.CUSTOMER_RISK_SCORE (
            ScoreDate, CustomerID, ChronicCategory, ModelName,
            ModelVersion, RiskScore, RiskBand, SourceAssetID
        ) VALUES (
            :ScoreDate, :CustomerID, :ChronicCategory, :ModelName,
            :ModelVersion, :RiskScore, :RiskBand, :SourceAssetID
        )
    """), params)
    count = conn.execute(text("""
        SELECT COUNT(*) FROM dbo.CUSTOMER_RISK_SCORE
        WHERE CustomerID = :customer AND ModelVersion = :version
    """), {"customer": customer_id, "version": version}).scalar_one()
    if count != 6:
        raise RuntimeError("Expected exactly six inserted candidate records")
    print("Temporary candidate rows inserted into InsuranceODS:", count)
    return version
