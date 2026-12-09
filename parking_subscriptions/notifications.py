import sqlite3
from datetime import date

from . import dates
from .subscriptions import list_subscriptions

# --- Section: Notifications ---
# Scans subscriptions and queues expiry and payment-due notifications in the
# outbox. Delivery is the orchestrator's job (see outbox.py).

EXPIRY_THRESHOLDS = (7, 3, 1, 0)


def _queue_notification(
    conn: sqlite3.Connection, subscription_id: int, kind: str, days_before: int, message: str, created_at: str
) -> int:
    """Queues an outbox row, ignoring a duplicate (subscription, kind, days_before).

    Returns:
        int: 1 if a new row was queued, 0 if it was already there.
    """
    cursor = conn.execute(
        "INSERT OR IGNORE INTO notifications_outbox "
        "(subscription_id, kind, days_before, message, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (subscription_id, kind, days_before, message, created_at),
    )
    return cursor.rowcount


def _expiry_soon_message(sub: dict, days_left: int) -> str:
    label = f"{sub['room']}호 " if sub.get("room") else ""
    if days_left == 0:
        return f"[정기 주차 알림] {label}{sub['plate_number']} 정기 주차권이 오늘({sub['end_date']}) 만료됩니다."
    return (
        f"[정기 주차 알림] {label}{sub['plate_number']} 정기 주차권이 "
        f"{sub['end_date']}에 만료됩니다 ({days_left}일 남음)."
    )


def _expired_message(sub: dict) -> str:
    label = f"{sub['room']}호 " if sub.get("room") else ""
    return f"[정기 주차 만료] {label}{sub['plate_number']} 정기 주차권이 만료되었습니다 ({sub['end_date']}). 갱신이 필요합니다."


def check_expiry(conn: sqlite3.Connection, today: date | None = None) -> dict:
    """Scans active subscriptions and queues expiry notifications.

    Queues an 'expiry_soon:<end_date>' notification at 7/3/1/0 days before
    end_date (keyed on the end date, so a subscription extended after its
    warnings went out is warned again before the new date), and
    an 'expired' notification (plus a status flip to 'expired') once the end
    date has passed. Uses INSERT OR IGNORE against a UNIQUE constraint so
    repeated runs never queue duplicate notifications for the same
    (subscription, kind, days_before).

    Args:
        conn: Open database connection.
        today: Override for "today" (used in tests); defaults to date.today().

    Returns:
        dict: {"checked": <active subscriptions scanned>, "queued": <notifications queued>}
    """
    today = today or date.today()
    active = list_subscriptions(conn, status="active")
    queued = 0
    created_at = dates.utc_timestamp()

    for sub in active:
        if sub["end_date"] is None:
            continue  # open-ended subscription: renews until cancelled

        end = dates.parse_date(sub["end_date"], "end_date")
        days_left = (end - today).days

        if days_left in EXPIRY_THRESHOLDS:
            queued += _queue_notification(
                conn, sub["id"], f"expiry_soon:{sub['end_date']}", days_left,
                _expiry_soon_message(sub, days_left), created_at,
            )

        if days_left < 0:
            conn.execute(
                "UPDATE subscriptions SET status = 'expired' WHERE id = ?", (sub["id"],)
            )
            queued += _queue_notification(conn, sub["id"], "expired", 0, _expired_message(sub), created_at)

    conn.commit()
    return {"checked": len(active), "queued": queued}


def _payment_due_message(sub: dict, due_date: date) -> str:
    label = f"{sub['room']}호 " if sub.get("room") else ""
    return (
        f"[정기 주차 미납] {label}{sub['plate_number']} 정기 주차 결제가 필요합니다 "
        f"(결제일: {due_date.isoformat()})."
    )


def check_payments(conn: sqlite3.Connection, today: date | None = None) -> dict:
    """Scans active subscriptions and queues one reminder per missed due date.

    See dates.next_due_date for how the due date rolls forward from the last
    payment. Keying the outbox row on the due date itself (rather than
    today's date) means a still-unpaid subscription gets exactly one
    reminder for that due date — not a fresh one every day — and a new
    reminder only appears once a *later* due date is also missed.

    Args:
        conn: Open database connection.
        today: Override for "today" (used in tests); defaults to date.today().

    Returns:
        dict: {"checked": <active subscriptions scanned>, "queued": <notifications queued>}
    """
    today = today or date.today()
    active = list_subscriptions(conn, status="active", today=today)
    queued = 0
    created_at = dates.utc_timestamp()

    for sub in active:
        if sub["paid_current_month"]:
            continue

        due_date = dates.next_due_date(sub)
        queued += _queue_notification(
            conn, sub["id"], f"payment_due:{due_date.isoformat()}", 0,
            _payment_due_message(sub, due_date), created_at,
        )

    conn.commit()
    return {"checked": len(active), "queued": queued}
