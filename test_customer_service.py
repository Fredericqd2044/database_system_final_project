from datetime import date, timedelta

from sqlalchemy import text

from database import engine
from quote_service import create_quote
from customer_service import respond_to_quote


with engine.connect() as conn:
    transaction = conn.begin()

    try:
        cases = [
            ("Accept quotation", True, False, "Accepted"),
            ("Decline quotation", False, False, "Declined"),
            ("Expired quotation", True, True, "Expired"),
        ]

        for name, accept, expired, expected in cases:

            quote = create_quote(
                conn,
                1,
                "SYN-HEALTH",
                "Individual",
                "Bronze",
            )

            quote_date = quote["QuoteDate"]

            if expired:
                quote_date = date.today() - timedelta(days=31)

                conn.execute(
                    text("""
                        UPDATE dbo.QUOTE
                        SET QuoteDate = :old_date,
                            ExpiryDate = :expiry_date
                        WHERE QuoteID = :quote_id
                          AND QuoteDate = :original_date
                    """),
                    {
                        "old_date": quote_date,
                        "expiry_date": date.today() - timedelta(days=1),
                        "quote_id": quote["QuoteID"],
                        "original_date": quote["QuoteDate"],
                    },
                )

            status = respond_to_quote(
                conn,
                quote["QuoteID"],
                quote_date,
                1,
                accept,
            )

            assert status == expected

            stored_status = conn.execute(
                text("""
                    SELECT Status
                    FROM dbo.QUOTE
                    WHERE QuoteID = :quote_id
                      AND QuoteDate = :quote_date
                """),
                {
                    "quote_id": quote["QuoteID"],
                    "quote_date": quote_date,
                },
            ).scalar_one()

            assert stored_status == expected

            print(f"PASS: {name} -> {stored_status}")

        print("\nAll 3 customer response tests passed.")

    finally:
        transaction.rollback()
        print("Test transaction rolled back.")

    count = conn.execute(
        text("SELECT COUNT(*) FROM dbo.QUOTE")
    ).scalar_one()

    print(f"Total existing quotes: {count}")
