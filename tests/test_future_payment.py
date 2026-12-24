from datetime import date, timedelta

import pytest

from parking_subscriptions import payments, subscriptions


def test_a_payment_dated_in_the_future_is_refused(conn):
    sub = subscriptions.register(conn, "12가3456", "2026-01-01", room="101")
    with pytest.raises(ValueError, match="future"):
        payments.mark_paid(conn, sub["id"], (date.today() + timedelta(days=1)).isoformat())
    assert payments.list_payments(conn, sub["id"]) == []
