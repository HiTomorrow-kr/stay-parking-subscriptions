import sqlite3
from datetime import date

from . import dates

# --- Section: Subscriptions ---
# Registration, lookup, update and cancellation of monthly parking
# subscriptions. This module has no knowledge of Telegram, Discord, or any
# other bot framework.


def register(
    conn: sqlite3.Connection,
    plate_number: str,
    start_date: str,
    end_date: str | None = None,
    room: str | None = None,
    guest_name: str | None = None,
    monthly_fee: int | None = None,
    created_by: str | None = None,
) -> dict:
    """Registers a new monthly parking subscription.

    Args:
        conn: Open database connection.
        plate_number: Vehicle plate number.
        start_date: Subscription start date (YYYY-MM-DD).
        end_date: Subscription end date (YYYY-MM-DD), or None for an
            open-ended subscription that renews until explicitly cancelled.
        room: Optional room/guest identifier.
        guest_name: Optional guest name.
        monthly_fee: Optional monthly fee amount.
        created_by: Identifier of who registered this (bot-specific user id).

    Returns:
        dict: The newly created subscription record.

    Raises:
        ValueError: If plate_number or room is missing, dates are malformed,
            end_date is not after start_date, or room already has an active
            subscription (one car per room — room is a fixed, permanent
            assignment for monthly parking, and the only way callers can
            look a subscription up again for pay/deactivate/show).
    """
    plate_number = (plate_number or "").strip()
    if not plate_number:
        raise ValueError("plate_number is required")

    room = (room or "").strip()
    if not room:
        raise ValueError("room is required")

    existing = conn.execute(
        "SELECT plate_number FROM subscriptions WHERE room = ? AND status = 'active'", (room,)
    ).fetchone()
    if existing:
        raise ValueError(
            f"Room {room!r} already has an active subscription ({existing['plate_number']})"
        )

    start = dates.parse_date(start_date, "start_date")
    end_iso = None
    if end_date is not None:
        end = dates.parse_date(end_date, "end_date")
        if end <= start:
            raise ValueError("end_date must be after start_date")
        end_iso = end.isoformat()

    created_at = dates.utc_timestamp()
    try:
        cursor = conn.execute(
            "INSERT INTO subscriptions "
            "(plate_number, room, guest_name, start_date, end_date, monthly_fee, "
            " status, created_by, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 'active', ?, ?)",
            (
                plate_number,
                room,
                guest_name,
                start.isoformat(),
                end_iso,
                monthly_fee,
                created_by,
                created_at,
            ),
        )
    except sqlite3.IntegrityError:
        # The pre-check above is a fast path for the common case; this is
        # the actual guard against two concurrent registrations racing past
        # that check for the same room (see idx_one_active_subscription_per_room).
        raise ValueError(f"Room {room!r} already has an active subscription")
    conn.commit()
    return get(conn, cursor.lastrowid)


def find_active_by_plate(conn: sqlite3.Connection, plate_number: str) -> dict:
    """Finds the single active subscription for a plate number.

    Lets callers (CLI, bots) identify a subscription by plate instead of by
    id, which nobody has memorized.

    Raises:
        ValueError: If there is no active subscription for that plate, or
            more than one (ambiguous — caller should use the id instead).
    """
    plate_number = (plate_number or "").strip()
    rows = conn.execute(
        "SELECT * FROM subscriptions WHERE plate_number = ? AND status = 'active'",
        (plate_number,),
    ).fetchall()
    if not rows:
        raise ValueError(f"No active subscription for plate {plate_number!r}")
    if len(rows) > 1:
        raise ValueError(f"Multiple active subscriptions for plate {plate_number!r}; use the id instead")
    return dict(rows[0])


def find_active_by_room(conn: sqlite3.Connection, room: str) -> dict:
    """Finds the single active subscription for a room number.

    Raises:
        ValueError: If there is no active subscription for that room, or
            more than one (ambiguous — caller should use the id instead).
    """
    room = (room or "").strip()
    rows = conn.execute(
        "SELECT * FROM subscriptions WHERE room = ? AND status = 'active'", (room,)
    ).fetchall()
    if not rows:
        raise ValueError(f"No active subscription for room {room!r}")
    if len(rows) > 1:
        raise ValueError(f"Multiple active subscriptions for room {room!r}; use the id instead")
    return dict(rows[0])


def get(conn: sqlite3.Connection, subscription_id: int) -> dict:
    """Fetches a single subscription by id.

    Raises:
        ValueError: If no subscription exists with that id.
    """
    row = conn.execute(
        "SELECT * FROM subscriptions WHERE id = ?", (subscription_id,)
    ).fetchone()
    if not row:
        raise ValueError(f"No subscription with id {subscription_id}")
    return dict(row)


def get_with_status(conn: sqlite3.Connection, subscription_id: int, today: date | None = None) -> dict:
    """Fetches a subscription with its computed paid_current_month status.

    For a detail view (as opposed to `get`, used internally by
    deactivate/mark_paid where the extra field isn't relevant).
    """
    sub = get(conn, subscription_id)
    sub["paid_current_month"] = dates.is_paid_up(sub, today or date.today())
    return sub


def list_subscriptions(
    conn: sqlite3.Connection, status: str | None = None, today: date | None = None
) -> list[dict]:
    """Lists subscriptions, optionally filtered by status.

    Args:
        conn: Open database connection.
        status: One of 'active' / 'expired' / 'cancelled', or None for all.
        today: Override for "today" (used in tests); defaults to date.today().

    Returns:
        list[dict]: Matching subscription records, ordered by room number
            (numerically; rooms are a fixed per-subscription assignment, so
            this is the natural sort for a human scanning the list), with
            subscriptions that have no room listed last. Each record
            includes a computed "paid_current_month" bool: whether the
            subscription is paid up through its next rolling due date (see
            dates.is_paid_up / dates.next_due_date) — not the calendar month.
    """
    today = today or date.today()
    # Purely-numeric rooms sort numerically; anything else (should not
    # normally happen, but room is free-text) sorts after them, alphabetically,
    # instead of silently collapsing to 0 under CAST(room AS INTEGER).
    order_by = (
        "ORDER BY room IS NULL, "
        "CASE WHEN room GLOB '[0-9]*' AND room NOT GLOB '*[^0-9]*' THEN 0 ELSE 1 END, "
        "CAST(room AS INTEGER), room"
    )
    if status:
        rows = conn.execute(
            f"SELECT * FROM subscriptions WHERE status = ? {order_by}", (status,)
        ).fetchall()
    else:
        rows = conn.execute(f"SELECT * FROM subscriptions {order_by}").fetchall()

    result = [dict(row) for row in rows]
    for r in result:
        r["paid_current_month"] = dates.is_paid_up(r, today)
    return result


def update(
    conn: sqlite3.Connection,
    subscription_id: int,
    end_date: str | None = None,
    guest_name: str | None = None,
    monthly_fee: int | None = None,
) -> dict:
    """Updates mutable fields of an existing subscription in place.

    Unlike deactivate()+register(), this never touches last_paid_date or
    status, so correcting a typo or extending a subscription doesn't reset
    its payment history.

    Args:
        conn: Open database connection.
        subscription_id: The subscription to update.
        end_date: New end date (YYYY-MM-DD), or None to leave unchanged.
        guest_name: New guest name, or None to leave unchanged.
        monthly_fee: New monthly fee, or None to leave unchanged.

    Returns:
        dict: The updated subscription record.

    Raises:
        ValueError: If no subscription exists with that id, no field was
            given to update, or end_date is malformed or not after the
            subscription's start_date.
    """
    sub = get(conn, subscription_id)  # raises if missing

    if end_date is None and guest_name is None and monthly_fee is None:
        raise ValueError("Nothing to update: pass end_date, guest_name, and/or monthly_fee")

    if end_date is not None:
        start = dates.parse_date(sub["start_date"], "start_date")
        end = dates.parse_date(end_date, "end_date")
        if end <= start:
            raise ValueError("end_date must be after start_date")
        conn.execute("UPDATE subscriptions SET end_date = ? WHERE id = ?", (end.isoformat(), subscription_id))

    if guest_name is not None:
        conn.execute("UPDATE subscriptions SET guest_name = ? WHERE id = ?", (guest_name, subscription_id))

    if monthly_fee is not None:
        conn.execute("UPDATE subscriptions SET monthly_fee = ? WHERE id = ?", (monthly_fee, subscription_id))

    conn.commit()
    return get(conn, subscription_id)


def deactivate(conn: sqlite3.Connection, subscription_id: int) -> dict:
    """Cancels a subscription so it no longer triggers expiry checks.

    Raises:
        ValueError: If no subscription exists with that id.
    """
    get(conn, subscription_id)  # raises if missing
    conn.execute(
        "UPDATE subscriptions SET status = 'cancelled' WHERE id = ?",
        (subscription_id,),
    )
    conn.commit()
    return get(conn, subscription_id)
