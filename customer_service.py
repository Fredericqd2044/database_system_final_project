from datetime import date

from sqlalchemy import text


def respond_to_quote(
    conn,
    quote_id,
    quote_date,
    customer_id,
    accept,
):
    quote = conn.execute(
        text("""
            SELECT Status, ExpiryDate
            FROM dbo.QUOTE WITH (UPDLOCK, ROWLOCK)
            WHERE QuoteID = :quote_id
              AND QuoteDate = :quote_date
              AND CustomerID = :customer_id
        """),
        {
            "quote_id": quote_id,
            "quote_date": quote_date,
            "customer_id": customer_id,
        },
    ).mappings().one_or_none()

    if quote is None:
        raise ValueError("Quotation not found.")

    if quote["Status"] != "Quoted":
        raise ValueError("Quotation is not open for acceptance.")

    if date.today() > quote["ExpiryDate"]:
        new_status = "Expired"
    elif accept:
        new_status = "Accepted"
    else:
        new_status = "Declined"

    result = conn.execute(
        text("""
            UPDATE dbo.QUOTE
            SET Status = :status
            WHERE QuoteID = :quote_id
              AND QuoteDate = :quote_date
              AND CustomerID = :customer_id
              AND Status = 'Quoted'
        """),
        {
            "status": new_status,
            "quote_id": quote_id,
            "quote_date": quote_date,
            "customer_id": customer_id,
        },
    )

    if result.rowcount != 1:
        raise RuntimeError("Quotation status update failed.")

    return new_status
