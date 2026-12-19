from datetime import date

from sqlalchemy import text


def get_quote(conn, quote_id, quote_date):
    quote = conn.execute(
        text("""
            SELECT *
            FROM dbo.QUOTE WITH (UPDLOCK, ROWLOCK)
            WHERE QuoteID = :quote_id
              AND QuoteDate = :quote_date
        """),
        {
            "quote_id": quote_id,
            "quote_date": quote_date,
        },
    ).mappings().one_or_none()

    if quote is None:
        raise ValueError("Quotation not found.")

    if date.today() > quote["ExpiryDate"]:
        raise ValueError("Quotation has expired.")

    return quote


def update_decision(
    conn,
    quote_id,
    quote_date,
    status,
    decision,
):
    result = conn.execute(
        text("""
            UPDATE dbo.QUOTE
            SET Status = :status,
                UnderwritingDecision = :decision
            WHERE QuoteID = :quote_id
              AND QuoteDate = :quote_date
        """),
        {
            "status": status,
            "decision": decision,
            "quote_id": quote_id,
            "quote_date": quote_date,
        },
    )

    if result.rowcount != 1:
        raise RuntimeError("Underwriting update failed.")

    return {
        "Status": status,
        "UnderwritingDecision": decision,
    }


def evaluate_underwriting(conn, quote_id, quote_date):
    quote = get_quote(conn, quote_id, quote_date)

    if quote["Status"] != "Accepted":
        raise ValueError("Quotation must be accepted first.")

    if quote["UnderwritingDecision"] is not None:
        raise ValueError("Quotation already has a decision.")

    if quote["RiskBandAtQuote"] == "Low":
        status = "Accepted"
        decision = "Auto-Approved"
    else:
        status = "Referred"
        decision = None

    return update_decision(
        conn,
        quote_id,
        quote_date,
        status,
        decision,
    )


def manual_underwriting(
    conn,
    quote_id,
    quote_date,
    approve,
):
    quote = get_quote(conn, quote_id, quote_date)

    if quote["Status"] != "Referred":
        raise ValueError("Quotation is not awaiting review.")

    if quote["UnderwritingDecision"] is not None:
        raise ValueError("Quotation already has a decision.")

    if approve:
        status = "Accepted"
        decision = "Manual-Approved"
    else:
        status = "Declined"
        decision = "Declined"

    return update_decision(
        conn,
        quote_id,
        quote_date,
        status,
        decision,
    )
