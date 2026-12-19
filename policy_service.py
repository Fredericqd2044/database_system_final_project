from datetime import date
from uuid import uuid4

from sqlalchemy import text

from underwriting_service import get_quote


def issue_policy(
    conn,
    quote_id,
    quote_date,
    signed,
    payment_attempts,
    rider_name,
    underwriter=None,
):
    quote = get_quote(conn, quote_id, quote_date)

    if quote["Status"] != "Accepted":
        raise ValueError("Quote must be accepted.")

    if quote["UnderwritingDecision"] not in (
        "Auto-Approved",
        "Manual-Approved",
    ):
        raise ValueError("Underwriting approval required.")

    if quote["ContractNumber"] is not None:
        raise ValueError("Policy already issued.")

    if not signed:
        raise ValueError("Application must be signed.")

    # Simulated payment gateway: maximum three attempts.
    paid = False

    for attempt, success in enumerate(
        payment_attempts[:3], start=1
    ):
        print(f"Payment attempt {attempt}: "
              f"{'Success' if success else 'Failed'}")

        if success:
            paid = True
            break

    if not paid:
        return {
            "Status": "Payment Failed",
            "ContractNumber": None,
        }

    contract_number = "DEMO-" + uuid4().hex[:24]

    if quote["UnderwritingDecision"] == "Auto-Approved":
        underwriter = "SYSTEM-DEMO"
    elif not underwriter:
        raise ValueError("Manual underwriter ID required.")

    params = {
        "contract": contract_number,
        "lob": quote["LineOfBusiness"],
        "series": quote["SeriesName"],
        "plan": quote["PlanName"],
        "premium": quote["QuotedPremium"],
        "today": date.today(),
        "rider": rider_name,
        "underwriter": underwriter,
        "quote_id": quote_id,
        "quote_date": quote_date,
    }

    # Verify that the required rider exists.
    rider = conn.execute(
        text("""
            SELECT RiderName
            FROM dbo.PRODUCT_RIDER
            WHERE LineOfBusiness = :lob
              AND SeriesName = :series
              AND PlanName = :plan
              AND RiderName = :rider
        """),
        params,
    ).scalar_one_or_none()

    if rider is None:
        raise ValueError("Product rider is not configured.")

    # Create the active contract.
    conn.execute(text("""
        INSERT INTO dbo.CONTRACT (
            ContractNumber,
            LineOfBusiness,
            SeriesName,
            PlanName,
            ActivityStatus,
            ActivityStatusDate,
            CoverageType,
            BillingMethod,
            ModalPremium,
            InforceFlag
        )
        VALUES (
            :contract, :lob, :series, :plan,
            'Active', :today, 'Individual',
            'Annual Invoice', :premium, 1
        )
    """), params)

    # Create the contract benefit.
    conn.execute(text("""
        INSERT INTO dbo.CONTRACT_BENEFIT (
            ContractNumber,
            LineOfBusiness,
            SeriesName,
            PlanName,
            RiderName
        )
        VALUES (
            :contract, :lob, :series, :plan, :rider
        )
    """), params)

    # Record the annual premium and signature date.
    conn.execute(text("""
        INSERT INTO dbo.CONTRACT_PREMIUM (
            PremiumCode,
            ContractNumber,
            LineOfBusiness,
            SeriesName,
            PlanName,
            RiderName,
            AnnualizedPremium,
            ProcessDate,
            AppSignDate
        )
        VALUES (
            'DEMO-FIRST', :contract,
            :lob, :series, :plan, :rider,
            :premium, :today, :today
        )
    """), params)

    # Record underwriting.
    conn.execute(text("""
        INSERT INTO dbo.CONTRACT_UNDERWRITING (
            Underwriter,
            ContractNumber,
            LineOfBusiness,
            SeriesName,
            PlanName
        )
        VALUES (
            :underwriter, :contract,
            :lob, :series, :plan
        )
    """), params)

    # Link the quotation to the issued contract.
    result = conn.execute(text("""
        UPDATE dbo.QUOTE
        SET ContractNumber = :contract
        WHERE QuoteID = :quote_id
          AND QuoteDate = :quote_date
          AND Status = 'Accepted'
          AND ContractNumber IS NULL
    """), params)

    if result.rowcount != 1:
        raise RuntimeError("Quote linkage failed.")

    return {
        "Status": "Policy Issued",
        "ContractNumber": contract_number,
        "AnnualPremium": quote["QuotedPremium"],
        "ActivityStatus": "Active",
        "InforceFlag": True,
        "PaymentMode": "Simulated",
    }
