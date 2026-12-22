# CSCI-GA.2433-001 Database Systems Final Project 

**Team:** Victoria Saintil & Frederic Dai  
**Repository:** `Fredericqd2044/database_system_final` (branch: `main`) 
**Domain:** Hybrid Insurance Data Architecture & Quote-to-Policy Workflow Application (Azure SQL ODS + ADLS Gen2 Lakehouse + ML Pipeline)

## Overview

This repository implements the software and ML workflow layer for **Database Systems Project Part 4**, building on the enterprise ER model, the optimized Azure SQL `InsuranceODS` schema and ADLS Gen2 medallion lakehouse design, and the ML/risk-scoring artifacts. The primary demonstrated end-to-end flow is the **quote-to-policy** workflow—combining customer/address/FIPS resolution, CDC PLACES prevalence context, Part III `LogisticRegression` risk scoring, `CUSTOMER_RISK_SCORE` persistence, and underwriting triage—supported by incremental refresh/retraining and test suites.

## Repository Structure

| File | Role |
| :--- | :--- |
| `app.py` | Application entry point / orchestration layer for the workflow service |
| `database.py` | Database connectivity, ORM/session management, and persistence helpers |
| `customer_service.py` | Customer profile, address, and lookup operations |
| `quote_service.py` | Quote generation and workflow coordination |
| `pricing.py` | Rate/tier calculation and risk-band pricing logic |
| `underwriting_service.py` | Underwriting triage, threshold checks, and review routing |
| `policy_service.py` | Policy binding, issuance, and contract lifecycle operations |
| `ml_workflow_module.py` | Data-driven ML module (feature alignment, SHA-256 change detection, retraining/versioning, scoring) |
| `risk_refresh_service.py` | Incremental data refresh and score synchronization service |
| `run_ml_demo.py` | Runnable CLI/demo script for ML scoring and pipeline execution |
| `test_customer_service.py` | Unit/integration tests for customer workflows |
| `test_policy_service.py` | Unit/integration tests for policy binding and lifecycle |
| `test_underwriting_service.py` | Unit/integration tests for underwriting rules and routing |
| `test_execution_plan.py` | Tests for query/execution plan behavior |
| `test_query_performance.py` | Performance and optimization verification tests |

> **External / Prior-Part Artifacts (kept in Part 1–3 archives / Azure):** ER diagrams & Part 1 report, Part 2 LaTeX/PDF report & Azure SQL/ADLS scripts, and Part 3 ML artifacts (`m1_model.joblib`, `m2_model.joblib`, `m3_model.joblib`, `make_customer_features.py`, `part3_ml_pipeline.py`, `customer_features.csv`, `customer_risk_score_m3.csv`).

## Architecture Summary

1. **Transactional & Hybrid Store (`InsuranceODS` + ADLS Gen2):** Stores core insurance entities, county/ZIP mappings, CDC PLACES indicators, `CUSTOMER_RISK_SCORE`, and lineage metadata alongside bronze/silver/gold lake zones.
2. **ML & Retraining Module (`ml_workflow_module.py` + `risk_refresh_service.py`):** Uses the Part III `LogisticRegression` pipeline, tracks dataset fingerprints/row deltas, writes versioned model snapshots, and emits `customer_id`, `chronic_condition`, `risk_score`, `risk_band` (`LOW` / `MODERATE` / `HIGH`), `model_version`, `scored_at_utc`, and `source_dataset_sha256`.
3. **Quote-to-Policy Services:** `customer_service.py` → `quote_service.py` → `pricing.py` / `ml_workflow_module.py` → `underwriting_service.py` → `policy_service.py`, exposed via `app.py` and `database.py`.

## Getting Started

```bash
git clone [https://github.com/Fredericqd2044/database_system_final.git](https://github.com/Fredericqd2044/database_system_final.git)
cd database_system_final
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt  # if present; otherwise install pandas, numpy, scikit-learn, joblib, pytest, and DB/ORM drivers
```

Configure your database connection settings (e.g., Azure SQL `InsuranceODS` credentials/env vars) before running live persistence workflows.

## Running the ML Demo & Tests

```bash
# Run ML workflow demonstration
python3 run_ml_demo.py

# Run test suite
pytest -v
```

## Governance & Notes

* **Human-in-the-Loop:** High-risk quotes or material pricing variances route to underwriting review rather than auto-binding.
* **Privacy & Lineage:** Keep PII/PHI masked or excluded from logs, preserve `model_version` and `source_dataset_sha256` on scored outputs, and avoid committing `.env` files or secrets.
