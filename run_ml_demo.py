"""Run the actual Q4 workflow using six newly computed, uncommitted M3 scores."""
import argparse
import inspect
from sqlalchemy import text
from database import engine
from pricing import calculate_premium
from app import run_application
from risk_refresh_service import load_cohort, run_synthetic_refresh, insert_demo_scores


def main(customer_id):
    if "conn" not in inspect.signature(calculate_premium).parameters:
        raise RuntimeError("Apply the same-connection pricing patch before running")
    with engine.connect() as conn:
        ids, cats = load_cohort(conn)
    if customer_id not in ids:
        raise ValueError("Select a customer from the existing M3 cohort")
    scores, audit = run_synthetic_refresh(ids, cats)
    version = audit["candidate_model_version"]

    with engine.connect() as conn:
        tx = conn.begin()
        try:
            args = (customer_id, "SYN-HEALTH", "Individual", "Bronze")
            old = calculate_premium(*args, conn=conn)
            print("\nBEFORE REFRESH")
            print("Version:", old["ModelVersion"], "Score:", old["RiskScoreAtQuote"],
                  "Band:", old["RiskBandAtQuote"], "Premium:", old["QuotedPremium"])
            insert_demo_scores(conn, scores, customer_id)
            new = calculate_premium(*args, conn=conn)
            print("\nAFTER REFRESH")
            print("Version:", new["ModelVersion"], "Score:", new["RiskScoreAtQuote"],
                  "Band:", new["RiskBandAtQuote"], "Premium:", new["QuotedPremium"])
            assert new["ModelVersion"] == version, "Pricing did not consume candidate scores"
            print("PASS: Pricing reads newly computed candidate scores from InsuranceODS")
            print(f"\nIn the application, enter Customer ID {customer_id}.")
            print("Accept quote, approve simulated review if requested, sign, and simulate payment.")
            run_application(conn)
            result = conn.execute(text("""
                SELECT q.QuoteID, q.CustomerID, q.ModelVersion, q.RiskScoreAtQuote,
                       q.RiskBandAtQuote, q.QuotedPremium, q.ContractNumber,
                       c.ActivityStatus, c.InforceFlag
                FROM dbo.QUOTE q
                JOIN dbo.CONTRACT c
                  ON q.ContractNumber = c.ContractNumber
                 AND q.LineOfBusiness = c.LineOfBusiness
                 AND q.SeriesName = c.SeriesName
                 AND q.PlanName = c.PlanName
                WHERE q.CustomerID = :customer AND q.ModelVersion = :version
            """), {"customer": customer_id, "version": version}).mappings().one()
            print("\nFINAL INTEGRATION VERIFICATION")
            for key, val in result.items():
                print(f"{key:<23}: {val}")
            assert result["RiskScoreAtQuote"] == new["RiskScoreAtQuote"]
            assert result["RiskBandAtQuote"] == new["RiskBandAtQuote"]
            assert result["QuotedPremium"] == new["QuotedPremium"]
            assert result["ActivityStatus"] == "Active" and result["InforceFlag"]
            print("PASS: Newly generated risk score flows into linked issued policy")
        finally:
            tx.rollback()
            print("\nTransaction rolled back (scores, quote, policy and related demo rows).")

        score_count = conn.execute(text("""
            SELECT COUNT(*) FROM dbo.CUSTOMER_RISK_SCORE
            WHERE ModelVersion = :version
        """), {"version": version}).scalar_one()
        quote_count = conn.execute(text("""
            SELECT COUNT(*) FROM dbo.QUOTE
            WHERE ModelVersion = :version
        """), {"version": version}).scalar_one()
        assert score_count == quote_count == 0
        print("PASS: No temporary candidate score or quotation remains")
        print("END-TO-END ML REFRESH DEMONSTRATION PASSED")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--customer", type=int, default=1)
    main(parser.parse_args().customer)
