from datetime import date, timedelta

from sqlalchemy import text

from database import engine
from pricing import calculate_premium


def create_quote(
    conn,
    customer_id,
    line_of_business,
    series_name,
    plan_name,
):
    pricing = calculate_premium(
        customer_id,
        line_of_business,
        series_name,
        plan_name,
        conn=conn,
    )

    quote_date = date.today()
    expiry_date = quote_date + timedelta(days=30)

    # UC2: Create the initial Draft quotation.
    quote_id = conn.execute(
        text("""
            INSERT INTO dbo.QUOTE (
                QuoteDate,
                CustomerID,
                LineOfBusiness,
                SeriesName,
                PlanName,
                Channel,
                Status,
                ExpiryDate,
                BasePremium,
                QuotedPremium
            )
            OUTPUT INSERTED.QuoteID
            VALUES (
                :quote_date,
                :customer_id,
                :lob,
                :series,
                :plan,
                'Online',
                'Draft',
                :expiry_date,
                :base_premium,
                :base_premium
            )
        """),
        {
            "quote_date": quote_date,
            "customer_id": customer_id,
            "lob": line_of_business,
            "series": series_name,
            "plan": plan_name,
            "expiry_date": expiry_date,
            "base_premium": pricing["BasePremium"],
        },
    ).scalar_one()

    print(f"Draft quote created: {quote_id}")

    # UC3: Persist the ML-based premium calculation.
    result = conn.execute(
        text("""
            UPDATE dbo.QUOTE
            SET
                Status = 'Quoted',
                RiskScoreAtQuote = :risk_score,
                RiskBandAtQuote = :risk_band,
                ModelVersion = :model_version,
                QuotedPremium = :quoted_premium
            WHERE QuoteID = :quote_id
              AND QuoteDate = :quote_date
              AND Status = 'Draft'
        """),
        {
            "risk_score": pricing["RiskScoreAtQuote"],
            "risk_band": pricing["RiskBandAtQuote"],
            "model_version": pricing["ModelVersion"],
            "quoted_premium": pricing["QuotedPremium"],
            "quote_id": quote_id,
            "quote_date": quote_date,
        },
    )

    if result.rowcount != 1:
        raise RuntimeError("Quote update failed.")

    quote = conn.execute(
        text("""
            SELECT *
            FROM dbo.QUOTE
            WHERE QuoteID = :quote_id
              AND QuoteDate = :quote_date
        """),
        {
            "quote_id": quote_id,
            "quote_date": quote_date,
        },
    ).mappings().one()

    return dict(quote)


if __name__ == "__main__":
    with engine.connect() as conn:
        transaction = conn.begin()

        try:
            quote = create_quote(
                conn,
                1,
                "SYN-HEALTH",
                "Individual",
                "Bronze",
            )

            print("\nGENERATED QUOTATION")
            print("=" * 50)

            for key, value in quote.items():
                print(f"{key:<22}: {value}")

            assert quote["Status"] == "Quoted"
            assert quote["QuotedPremium"] == 3240
            assert quote["RiskBandAtQuote"] == "Low"
            assert quote["ModelVersion"] == "v1.0"

            print("\nAll quote assertions passed.")

        finally:
            transaction.rollback()
            print("Test transaction rolled back.")

        count = conn.execute(
            text("SELECT COUNT(*) FROM dbo.QUOTE")
        ).scalar_one()

        print(f"Total existing quotes: {count}")
