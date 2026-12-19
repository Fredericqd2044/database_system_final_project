from sqlalchemy import text

from database import engine
from quote_service import create_quote
from customer_service import respond_to_quote
from underwriting_service import (
    evaluate_underwriting,
    manual_underwriting,
)
from policy_service import issue_policy


def heading(title):
    print("\n" + "=" * 65)
    print(title)
    print("=" * 65)


def display(data):
    for key, value in data.items():
        print(f"{key:<25}: {value}")


def confirm(prompt):
    while True:
        answer = input(prompt + " (y/n): ").strip().lower()

        if answer in ("y", "n"):
            return answer == "y"

        print("Please enter y or n.")


def run_application(conn):

    heading("INSURANCE QUOTE-TO-POLICY APPLICATION")
    print("Azure SQL Database: InsuranceODS")
    print("Synthetic demonstration mode")
    print("All database changes will be rolled back.")

    heading("STEP 1: CUSTOMER SELECTION")

    customer_id = int(input("Enter Customer ID: "))

    customer = conn.execute(text("""
        SELECT CustomerID
        FROM dbo.CUSTOMER
        WHERE CustomerID = :customer_id
    """), {
        "customer_id": customer_id,
    }).mappings().one_or_none()

    if customer is None:
        raise ValueError("Customer not found.")

    display(customer)

    heading("STEP 2: PRODUCT SELECTION")

    # This demonstration uses the verified individual Bronze plan.
    lob = "SYN-HEALTH"
    series = "Individual"
    plan = "Bronze"

    product = conn.execute(text("""
        SELECT
            LineOfBusiness,
            SeriesName,
            PlanName,
            Description,
            AnnualizedPremium
        FROM dbo.PRODUCT_PLAN
        WHERE LineOfBusiness = :lob
          AND SeriesName = :series
          AND PlanName = :plan
    """), {
        "lob": lob,
        "series": series,
        "plan": plan,
    }).mappings().one()

    display(product)

    if not confirm("Request quotation for this plan"):
        return

    heading("STEP 3: ML-BASED PREMIUM AND QUOTATION")

    quote = create_quote(
        conn, customer_id, lob, series, plan
    )

    display(quote)

    qid = quote["QuoteID"]
    qdate = quote["QuoteDate"]

    heading("STEP 4: CUSTOMER RESPONSE")

    accepted = confirm("Accept this quotation")

    status = respond_to_quote(
        conn, qid, qdate, customer_id, accepted
    )

    print("Quotation status:", status)

    if status != "Accepted":
        return

    heading("STEP 5: UNDERWRITING")

    decision = evaluate_underwriting(
        conn, qid, qdate
    )

    display(decision)

    underwriter = None

    if decision["Status"] == "Referred":
        print("\nSimulated human underwriting review.")

        approved = confirm("Underwriter approves application")

        if approved:
            underwriter = input(
                "Enter demo underwriter ID: "
            ).strip()

            if not underwriter or len(underwriter) > 50:
                raise ValueError("Invalid underwriter ID.")

        decision = manual_underwriting(
            conn, qid, qdate, approved
        )

        display(decision)

    if decision["Status"] != "Accepted":
        print("Application was not approved.")
        return

    heading("STEP 6: SIGNATURE AND SIMULATED PAYMENT")

    signed = confirm("Sign the application")

    if not signed:
        print("Application not signed.")
        return

    attempts = []

    for attempt in range(1, 4):
        success = confirm(
            f"Simulate successful payment attempt {attempt}"
        )

        attempts.append(success)

        if success:
            break

    # Temporary synthetic reference data.
    conn.execute(text("""
        IF NOT EXISTS (
            SELECT 1
            FROM dbo.PRODUCT_RIDER
            WHERE LineOfBusiness = 'SYN-HEALTH'
              AND SeriesName = 'Individual'
              AND PlanName = 'Bronze'
              AND RiderName = 'DEMO-BASE'
        )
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

    heading("STEP 7: POLICY ISSUANCE")

    result = issue_policy(
        conn,
        qid,
        qdate,
        signed=signed,
        payment_attempts=attempts,
        rider_name="DEMO-BASE",
        underwriter=underwriter,
    )

    display(result)

    if result["Status"] != "Policy Issued":
        print("No policy was issued.")
        return

    heading("STEP 8: POLICY SUMMARY")

    summary = conn.execute(text("""
        SELECT
            q.QuoteID,
            q.CustomerID,
            q.PlanName,
            q.BasePremium,
            q.RiskScoreAtQuote,
            q.RiskBandAtQuote,
            q.ModelVersion,
            q.QuotedPremium,
            q.UnderwritingDecision,
            c.ContractNumber,
            c.ActivityStatus,
            c.InforceFlag
        FROM dbo.QUOTE q
        JOIN dbo.CONTRACT c
          ON q.ContractNumber = c.ContractNumber
         AND q.LineOfBusiness = c.LineOfBusiness
         AND q.SeriesName = c.SeriesName
         AND q.PlanName = c.PlanName
        WHERE q.QuoteID = :qid
          AND q.QuoteDate = :qdate
    """), {
        "qid": qid,
        "qdate": qdate,
    }).mappings().one()

    display(summary)

    heading("STEP 9: DEMONSTRATION NOTIFICATION")

    print(f"Customer ID: {customer_id}")
    print("Your demonstration policy has been issued.")
    print(f"Policy number: {result['ContractNumber']}")
    print(f"Annual premium: ${result['AnnualPremium']}")
    print("Notification displayed locally; no email sent.")

    heading("WORKFLOW COMPLETED SUCCESSFULLY")


if __name__ == "__main__":
    with engine.connect() as conn:
        transaction = conn.begin()

        try:
            run_application(conn)

        except Exception as error:
            print(f"\nApplication error: {error}")
            raise

        finally:
            transaction.rollback()
            print("\nDemonstration transaction rolled back.")
            print("No permanent database records created.")
