from sqlalchemy import text

from database import engine
from quote_service import create_quote
from customer_service import respond_to_quote
from underwriting_service import (
    evaluate_underwriting,
    manual_underwriting,
)


with engine.connect() as conn:
    transaction = conn.begin()

    try:
        cases = [
            (1, "Low", None, "Accepted", "Auto-Approved"),
            (4, "Medium", True, "Accepted", "Manual-Approved"),
            (2, "High", False, "Declined", "Declined"),
            (601, None, None, "Referred", None),
        ]

        for customer_id, band, manual, status, decision in cases:
            quote = create_quote(
                conn,
                customer_id,
                "SYN-HEALTH",
                "Individual",
                "Bronze",
            )

            quote_id = quote["QuoteID"]
            quote_date = quote["QuoteDate"]

            assert quote["RiskBandAtQuote"] == band

            respond_to_quote(
                conn,
                quote_id,
                quote_date,
                customer_id,
                True,
            )

            result = evaluate_underwriting(
                conn,
                quote_id,
                quote_date,
            )

            if band != "Low":
                assert result["Status"] == "Referred"
                assert result["UnderwritingDecision"] is None

            if manual is not None:
                result = manual_underwriting(
                    conn,
                    quote_id,
                    quote_date,
                    manual,
                )

            assert result["Status"] == status
            assert result["UnderwritingDecision"] == decision

            stored = conn.execute(
                text("""
                    SELECT Status, UnderwritingDecision
                    FROM dbo.QUOTE
                    WHERE QuoteID = :quote_id
                      AND QuoteDate = :quote_date
                """),
                {
                    "quote_id": quote_id,
                    "quote_date": quote_date,
                },
            ).mappings().one()

            assert stored["Status"] == status
            assert stored["UnderwritingDecision"] == decision

            print(
                f"PASS: Customer {customer_id} | "
                f"Risk: {band} | "
                f"Status: {status} | "
                f"Decision: {decision}"
            )

        print("\nAll 4 underwriting tests passed.")

    finally:
        transaction.rollback()
        print("Test transaction rolled back.")

    count = conn.execute(
        text("SELECT COUNT(*) FROM dbo.QUOTE")
    ).scalar_one()

    print(f"Total existing quotes: {count}")
