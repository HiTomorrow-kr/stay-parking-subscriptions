import sqlite3
from datetime import date

from . import dates
from .subscriptions import get

# --- Section: Payments ---
# Payment history. subscriptions.last_paid_date is kept in sync here as a
# cache of the latest recorded payment.


def _sync_last_paid_date(conn: sqlite3.Connection, subscription_id: int) -> None:
    """Recomputes subscriptions.last_paid_date from the payments table.

    Taking MAX(paid_date) means recording a back-dated payment never pulls
    the due date backwards, and deleting the latest payment falls back to
    the one before it (or NULL when no payments remain).
    """
    conn.execute(
        "UPDATE subscriptions SET last_paid_date = "
        "(SELECT MAX(paid_date) FROM payments WHERE subscription_id = ?) "
        "WHERE id = ?",
        (subscription_id, subscription_id),
    )


def mark_paid(
    conn: sqlite3.Connection,
    subscription_id: int,
    paid_date: str | None = None,
    amount: int | None = None,
    note: str | None = None,
    created_by: str | None = None,
) -> dict:
    """Records a payment for a subscription in its payment history.

    Args:
        conn: Open database connection.
        subscription_id: The subscription being paid for.
        paid_date: Date the payment was made (YYYY-MM-DD), or None for today.
        amount: Amount paid, or None to use the subscription's current
            monthly_fee (which may itself be None).
        note: Optional free-text memo (payment method, etc.).
        created_by: Identifier of who recorded this (bot-specific user id).

    Returns:
        dict: The updated subscription record.

    Raises:
        ValueError: If no subscription exists with that id, paid_date is
            malformed or in the future, or amount is negative.
    """
    sub = get(conn, subscription_id)  # raises if missing
    paid = dates.parse_date(paid_date, "paid_date") if paid_date else date.today()
    if paid > date.today():
        # A mistyped year would count as paid until then, silencing the reminders.
        raise ValueError(f"paid_date must not be in the future: {paid.isoformat()}")
    if amount is None:
        amount = sub["monthly_fee"]
    elif amount < 0:
        raise ValueError("amount must not be negative")

    created_at = dates.utc_timestamp()
    conn.execute(
        "INSERT INTO payments (subscription_id, paid_date, amount, note, created_by, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (subscription_id, paid.isoformat(), amount, note, created_by, created_at),
    )
    _sync_last_paid_date(conn, subscription_id)
    conn.commit()
    return get(conn, subscription_id)


def list_payments(conn: sqlite3.Connection, subscription_id: int) -> list[dict]:
    """Lists a subscription's recorded payments, most recent first.

    Raises:
        ValueError: If no subscription exists with that id.
    """
    get(conn, subscription_id)  # raises if missing
    rows = conn.execute(
        "SELECT * FROM payments WHERE subscription_id = ? ORDER BY paid_date DESC, id DESC",
        (subscription_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def delete_payment(conn: sqlite3.Connection, payment_id: int) -> dict:
    """Deletes a mistakenly recorded payment.

    Returns:
        dict: The updated subscription record the payment belonged to.

    Raises:
        ValueError: If no payment exists with that id.
    """
    row = conn.execute(
        "SELECT subscription_id FROM payments WHERE id = ?", (payment_id,)
    ).fetchone()
    if not row:
        raise ValueError(f"No payment with id {payment_id}")
    conn.execute("DELETE FROM payments WHERE id = ?", (payment_id,))
    _sync_last_paid_date(conn, row["subscription_id"])
    conn.commit()
    return get(conn, row["subscription_id"])
