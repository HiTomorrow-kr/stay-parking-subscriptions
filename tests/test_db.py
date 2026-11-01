from parking_subscriptions import db


def test_connect_sets_a_busy_timeout(tmp_path, monkeypatch):
    monkeypatch.setenv("PARKING_SUBSCRIPTIONS_DB_PATH", str(tmp_path / "test.db"))
    conn = db.connect()
    try:
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
    finally:
        conn.close()


def test_connect_leaves_no_open_transaction(tmp_path, monkeypatch):
    # Regression test: the payments backfill opened a write transaction even
    # when it copied nothing, so a second connection's BEGIN IMMEDIATE failed.
    monkeypatch.setenv("PARKING_SUBSCRIPTIONS_DB_PATH", str(tmp_path / "test.db"))
    first = db.connect()
    second = db.connect()
    try:
        assert not first.in_transaction
        assert not second.in_transaction
        second.execute("BEGIN IMMEDIATE")
        second.rollback()
    finally:
        first.close()
        second.close()
