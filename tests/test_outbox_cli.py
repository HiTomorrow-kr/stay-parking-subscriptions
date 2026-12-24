import json
from datetime import date

from parking_subscriptions import cli, db, notifications, subscriptions


def _run(capsys, *argv):
    assert cli.main(list(argv)) == 0
    return json.loads(capsys.readouterr().out)["data"]


def test_pending_lists_unsent_and_mark_sent_clears_it(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PARKING_SUBSCRIPTIONS_DB_PATH", str(tmp_path / "test.db"))
    conn = db.connect()
    subscriptions.register(conn, plate_number="12가3456", start_date="2026-09-01", room="101")
    notifications.check_payments(conn, today=date(2026, 9, 2))
    conn.close()

    [item] = _run(capsys, "outbox-pending")
    assert item["message"]

    _run(capsys, "outbox-mark-sent", "--id", str(item["id"]))
    assert _run(capsys, "outbox-pending") == []
