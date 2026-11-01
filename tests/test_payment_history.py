import sqlite3

import pytest

from parking_subscriptions import db, subscriptions


def _register(conn, monthly_fee=None):
    return subscriptions.register(
        conn, plate_number="12가3456", start_date="2026-09-01", room="101", monthly_fee=monthly_fee
    )


def test_each_payment_is_kept_in_history(conn):
    sub = _register(conn)
    subscriptions.mark_paid(conn, sub["id"], "2026-09-01")
    subscriptions.mark_paid(conn, sub["id"], "2026-10-01")

    history = subscriptions.list_payments(conn, sub["id"])
    assert [p["paid_date"] for p in history] == ["2026-10-01", "2026-09-01"]


def test_amount_defaults_to_the_monthly_fee(conn):
    sub = _register(conn, monthly_fee=150000)
    subscriptions.mark_paid(conn, sub["id"], "2026-09-01")
    subscriptions.update(conn, sub["id"], monthly_fee=160000)
    subscriptions.mark_paid(conn, sub["id"], "2026-10-01")

    history = subscriptions.list_payments(conn, sub["id"])
    # The fee in effect at payment time is preserved, not the current one.
    assert [p["amount"] for p in history] == [160000, 150000]


def test_explicit_amount_and_note_are_recorded(conn):
    sub = _register(conn, monthly_fee=150000)
    subscriptions.mark_paid(conn, sub["id"], "2026-09-01", amount=100000, note="계좌이체", created_by="42")

    (payment,) = subscriptions.list_payments(conn, sub["id"])
    assert payment["amount"] == 100000
    assert payment["note"] == "계좌이체"
    assert payment["created_by"] == "42"


def test_negative_amount_is_rejected(conn):
    sub = _register(conn)
    with pytest.raises(ValueError):
        subscriptions.mark_paid(conn, sub["id"], "2026-09-01", amount=-1)


def test_back_dated_payment_does_not_move_last_paid_date_backwards(conn):
    sub = _register(conn)
    subscriptions.mark_paid(conn, sub["id"], "2026-10-01")
    updated = subscriptions.mark_paid(conn, sub["id"], "2026-09-01")
    assert updated["last_paid_date"] == "2026-10-01"


def test_delete_payment_falls_back_to_the_previous_one(conn):
    sub = _register(conn)
    subscriptions.mark_paid(conn, sub["id"], "2026-09-01")
    subscriptions.mark_paid(conn, sub["id"], "2026-10-01")
    latest = subscriptions.list_payments(conn, sub["id"])[0]

    updated = subscriptions.delete_payment(conn, latest["id"])
    assert updated["last_paid_date"] == "2026-09-01"


def test_deleting_the_only_payment_clears_last_paid_date(conn):
    sub = _register(conn)
    subscriptions.mark_paid(conn, sub["id"], "2026-09-01")
    (payment,) = subscriptions.list_payments(conn, sub["id"])

    updated = subscriptions.delete_payment(conn, payment["id"])
    assert updated["last_paid_date"] is None


def test_delete_unknown_payment_raises(conn):
    with pytest.raises(ValueError):
        subscriptions.delete_payment(conn, 999)


def test_connect_carries_over_last_paid_date_from_an_old_database(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript(
        "CREATE TABLE subscriptions ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT, plate_number TEXT NOT NULL, room TEXT,"
        " guest_name TEXT, start_date TEXT NOT NULL, end_date TEXT, monthly_fee INTEGER,"
        " status TEXT NOT NULL DEFAULT 'active', created_by TEXT, created_at TEXT NOT NULL,"
        " last_paid_date TEXT);"
        "INSERT INTO subscriptions (plate_number, room, start_date, created_at, last_paid_date)"
        " VALUES ('12가3456', '101', '2026-09-01', '2026-09-01 00:00:00', '2026-09-05');"
        "INSERT INTO subscriptions (plate_number, room, start_date, created_at)"
        " VALUES ('34나5678', '102', '2026-09-01', '2026-09-01 00:00:00');"
    )
    old.commit()
    old.close()

    monkeypatch.setenv("PARKING_SUBSCRIPTIONS_DB_PATH", str(path))
    conn = db.connect()
    try:
        (payment,) = subscriptions.list_payments(conn, 1)
        assert payment["paid_date"] == "2026-09-05"
        assert payment["amount"] is None
        assert subscriptions.list_payments(conn, 2) == []

        # Running the migration again must not duplicate the row.
        conn.close()
        conn = db.connect()
        assert len(subscriptions.list_payments(conn, 1)) == 1
    finally:
        conn.close()
