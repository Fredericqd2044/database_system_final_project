from sqlalchemy import text

from database import engine
from quote_service import create_quote
from customer_service import respond_to_quote
from underwriting_service import evaluate_underwriting
from policy_service import issue_policy


tables = [
    "QUOTE",
    "CONTRACT",
    "PRODUCT_RIDER",
    "CONTRACT_BENEFIT",
    "CONTRACT_PREMIUM",
    "CONTRACT_UNDERWRITING",
]


def counts(conn):
    return {
        table: conn.execute(
            text(f"SELECT COUNT(*) FROM dbo.[{table}]")
        ).scalar_one()
        for table in tables
    }


with engine.connect() as conn:
    transaction = conn.begin()

    try:
        before = counts(conn)

        # Temporary synthetic reference data.
        conn.execute(text("""
            INSERT INTO dbo.PRODUCT_RIDER (
                LineOfBusiness,
                SeriesName,
                PlanName,
                RiderName,
                Description
            )
            VALUES (
                'SYN-HEALTH',
                'Individual',
                'Bronze',
                'DEMO-BASE',
                'Synthetic demonstration benefit'
            )
        """))

        quote = create_quote(
            conn,
            1,
            "SYN-HEALTH",
            "Individual",
            "Bronze",
        )

        qid = quote["QuoteID"]
        qdate = quote["QuoteDate"]

        respond_to_quote(
            conn, qid, qdate, 1, True
        )

        decision = evaluate_underwriting(
            conn, qid, qdate
        )

        assert decision["UnderwritingDecision"] == "Auto-Approved"

        print("\nTEST 1: THREE FAILED PAYMENTS")

        failed = issue_policy(
            conn, qid, qdate,
            signed=True,
            payment_attempts=[False, False, False],
            rider_name="DEMO-BASE",
        )

        assert failed["Status"] == "Payment Failed"
        assert failed["ContractNumber"] is None

        current = counts(conn)

        for table in [
            "CONTRACT",
            "CONTRACT_BENEFIT",
            "CONTRACT_PREMIUM",
            "CONTRACT_UNDERWRITING",
        ]:
            assert current[table] == before[table]

        stored = conn.execute(text("""
            SELECT Status, ContractNumber
            FROM dbo.QUOTE
            WHERE QuoteID = :qid
              AND QuoteDate = :qdate
        """), {
            "qid": qid,
            "qdate": qdate,
        }).mappings().one()

        assert stored["Status"] == "Accepted"
        assert stored["ContractNumber"] is None

        print("PASS: No policy issued after payment failure.")

        print("\nTEST 2: SUCCESSFUL PAYMENT")

        result = issue_policy(
            conn, qid, qdate,
            signed=True,
            payment_attempts=[True],
            rider_name="DEMO-BASE",
        )

        assert result["Status"] == "Policy Issued"
        assert result["AnnualPremium"] == 3240

        for key, value in result.items():
            print(f"{key}: {value}")

        print("\nTEST 3: DATABASE VERIFICATION")

        stored = conn.execute(text("""
            SELECT
                q.QuoteID,
                q.CustomerID,
                q.RiskBandAtQuote,
                q.ModelVersion,
                q.QuotedPremium,
                q.UnderwritingDecision,
                c.ContractNumber,
                c.ActivityStatus,
                c.InforceFlag,
                p.AnnualizedPremium,
                p.AppSignDate,
                p.ProcessDate,
                u.Underwriter
            FROM dbo.QUOTE q
            JOIN dbo.CONTRACT c
              ON q.ContractNumber = c.ContractNumber
             AND q.LineOfBusiness = c.LineOfBusiness
             AND q.SeriesName = c.SeriesName
             AND q.PlanName = c.PlanName
            JOIN dbo.CONTRACT_PREMIUM p
              ON c.ContractNumber = p.ContractNumber
             AND c.LineOfBusiness = p.LineOfBusiness
             AND c.SeriesName = p.SeriesName
             AND c.PlanName = p.PlanName
            JOIN dbo.CONTRACT_UNDERWRITING u
              ON c.ContractNumber = u.ContractNumber
             AND c.LineOfBusiness = u.LineOfBusiness
             AND c.SeriesName = u.SeriesName
             AND c.PlanName = u.PlanName
            WHERE q.QuoteID = :qid
              AND q.QuoteDate = :qdate
        """), {
            "qid": qid,
            "qdate": qdate,
        }).mappings().one()

        for key, value in stored.items():
            print(f"{key:<24}: {value}")

        assert stored["ActivityStatus"] == "Active"
        assert stored["InforceFlag"]
        assert stored["AnnualizedPremium"] == 3240

        after = counts(conn)

        for table in tables:
            assert after[table] == before[table] + 1

        print("\nAll 3 policy workflow tests passed.")

    finally:
        transaction.rollback()
        print("\nTest transaction rolled back.")

    restored = counts(conn)

    assert restored == before

    print("\nDATABASE RECORD COUNTS")

    for table in tables:
        print(f"{table:<28}: {restored[table]}")

    print("\nPASS: Original record counts restored.")
