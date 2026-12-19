from contextlib import nullcontext
from decimal import Decimal, ROUND_HALF_UP
from database import engine
from sqlalchemy import text


RISK_FACTORS = {
    "Low": Decimal("0.90"),
    "Medium": Decimal("1.00"),
    "High": Decimal("1.25"),
}


def calculate_premium(
    customer_id,
    line_of_business,
    series_name,
    plan_name,
    *,
    conn=None,
):
    with (engine.connect() if conn is None else nullcontext(conn)) as conn:

        # Verify that the customer exists.
        customer = conn.execute(
            text("""
                SELECT CustomerID
                FROM dbo.CUSTOMER
                WHERE CustomerID = :customer_id
            """),
            {"customer_id": customer_id},
        ).scalar_one_or_none()

        if customer is None:
            raise ValueError("Customer does not exist.")

        # Retrieve the existing plan premium.
        plan = conn.execute(
            text("""
                SELECT AnnualizedPremium
                FROM dbo.PRODUCT_PLAN
                WHERE LineOfBusiness = :lob
                  AND SeriesName = :series
                  AND PlanName = :plan
            """),
            {
                "lob": line_of_business,
                "series": series_name,
                "plan": plan_name,
            },
        ).mappings().one_or_none()

        if plan is None:
            raise ValueError("Insurance plan does not exist.")

        if plan["AnnualizedPremium"] is None:
            raise ValueError("Plan has no configured premium.")

        base_premium = plan["AnnualizedPremium"]

        # Retrieve the latest score for each chronic condition,
        # then select the highest risk band.
        risk = conn.execute(
            text("""
                WITH LatestScores AS (
                    SELECT *,
                        ROW_NUMBER() OVER (
                            PARTITION BY ChronicCategory
                            ORDER BY ScoreDate DESC, ScoreID DESC
                        ) AS rn
                    FROM dbo.CUSTOMER_RISK_SCORE
                    WHERE CustomerID = :customer_id
                )
                SELECT TOP 1
                    RiskScore,
                    RiskBand,
                    ModelName,
                    ModelVersion,
                    ChronicCategory,
                    ScoreDate
                FROM LatestScores
                WHERE rn = 1
                ORDER BY
                    CASE RiskBand
                        WHEN 'High' THEN 3
                        WHEN 'Medium' THEN 2
                        WHEN 'Low' THEN 1
                        ELSE 0
                    END DESC,
                    RiskScore DESC,
                    ScoreID DESC
            """),
            {"customer_id": customer_id},
        ).mappings().one_or_none()

        if risk is None:
            risk_band = None
            risk_score = None
            model_version = None
            factor = Decimal("1.00")
            review_required = True
        else:
            risk_band = risk["RiskBand"]
            risk_score = risk["RiskScore"]
            model_version = risk["ModelVersion"]
            factor = RISK_FACTORS[risk_band]
            review_required = risk_band != "Low"

        quoted_premium = (
            base_premium * factor
        ).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP,
        )

        return {
            "CustomerID": customer_id,
            "LineOfBusiness": line_of_business,
            "SeriesName": series_name,
            "PlanName": plan_name,
            "BasePremium": base_premium,
            "RiskScoreAtQuote": risk_score,
            "RiskBandAtQuote": risk_band,
            "ModelVersion": model_version,
            "RiskFactor": factor,
            "QuotedPremium": quoted_premium,
            "ReviewRequired": review_required,
        }


if __name__ == "__main__":
    for customer_id in [1, 4, 2, 601]:
        result = calculate_premium(
            customer_id,
            "SYN-HEALTH",
            "Individual",
            "Bronze",
        )

        print("\n" + "=" * 50)

        for key, value in result.items():
            print(f"{key:<22}: {value}")
