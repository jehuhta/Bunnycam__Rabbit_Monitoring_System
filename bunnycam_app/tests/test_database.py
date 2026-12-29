import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone

import httpx
import pytest


APP_KEYS = {
    "captures": ("id",),
    "app_settings": ("setting_key",),
    "notification_limits": ("scope",),
    "annotation_sets": ("capture_id",),
    "annotations": ("id",),
    "rabbit_sightings": ("capture_id", "rabbit_id"),
    "visit_records": ("visit_id",),
    "model_overlays": ("capture_id",),
}
QUERY_KEYS = {
    "visits": ("visit_id",),
    "alerts": ("alert_id",),
    "uptime": ("device_id", "start_at"),
}


def check_keys(db, expected):
    tables = {row[0] for row in db.execute(
        "SELECT name FROM sqlite_schema WHERE type = 'table' AND name NOT GLOB 'sqlite_*'"
    )}
    assert tables == expected.keys(), "Update primary key checks when adding or removing tables"
    for table, key in expected.items():
        columns = db.execute(f'PRAGMA table_info("{table}")').fetchall()
        primary = sorted((column[5], column[1]) for column in columns if column[5])
        assert tuple(name for _, name in primary) == key, table
        assert db.execute(f'SELECT 1 FROM "{table}" LIMIT 1').fetchone(), table
        # A fresh filename isolates the captures primary key from its separate UNIQUE constraint.
        values = ", ".join("'other.jpg'" if column[1] == "filename" else f'"{column[1]}"'
                           for column in columns)
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE constraint failed") as error:
            db.execute(f'INSERT INTO "{table}" SELECT {values} FROM "{table}" LIMIT 1')
        assert error.value.sqlite_errorcode in (
            sqlite3.SQLITE_CONSTRAINT_PRIMARYKEY, sqlite3.SQLITE_CONSTRAINT_ROWID,
        ), table
        for name in key:
            column_type = next(column[2] for column in columns if column[1] == name)
            if column_type == "INTEGER":
                # SQLite assigns an integer row ID automatically.
                continue
            with pytest.raises(sqlite3.IntegrityError, match="NOT NULL|cannot be NULL"):
                db.execute(f'UPDATE "{table}" SET "{name}" = NULL')
            null_values = ", ".join("NULL" if col[1] == name else f'"{col[1]}"' for col in columns)
            if table == "captures":
                null_values = null_values.replace('"filename"', "'other.jpg'")
            with pytest.raises(sqlite3.IntegrityError, match="NOT NULL|cannot be NULL"):
                db.execute(f'INSERT INTO "{table}" SELECT {null_values} FROM "{table}" LIMIT 1')


def test_database_primary_keys(web, tmp_path, monkeypatch):
    """All eight application tables reject duplicate and null keys, including legacy databases."""
    legacy = tmp_path / "legacy.sqlite3"
    with closing(sqlite3.connect(legacy)) as db:
        db.executescript("""
            CREATE TABLE notification_limits (scope TEXT PRIMARY KEY, next_allowed INTEGER NOT NULL);
            INSERT INTO notification_limits VALUES ('reply', 123);
        """)
    monkeypatch.setattr(web, "DB_PATH", legacy)
    web.init_db()
    web.init_db()
    with closing(web.connect_db()) as db:
        assert db.execute("SELECT next_allowed FROM notification_limits WHERE scope='reply'").fetchone()[0] == 123
        with pytest.raises(sqlite3.IntegrityError, match="cannot be NULL"):
            db.execute("INSERT INTO notification_limits VALUES (NULL, 1)")
        with pytest.raises(sqlite3.IntegrityError, match="cannot be NULL"):
            db.execute("UPDATE notification_limits SET scope=NULL")
    monkeypatch.undo()
    with closing(web.connect_db()) as source, closing(sqlite3.connect(":memory:")) as db:
        source.backup(db)
        db.executescript("""
            INSERT INTO captures (id, filename, device_id, image_type, received_at)
                VALUES ('frame', 'frame.jpg', 'box', 'sample', '2026-01-01');
            INSERT INTO notification_limits VALUES ('test', 1);
            INSERT INTO annotation_sets VALUES ('frame', '2026-01-01');
            INSERT INTO annotations VALUES (1, 'frame', 0, 0.5, 0.5, 0.2, 0.2);
            INSERT INTO rabbit_sightings VALUES ('frame', 'aune', '2026-01-01', 0.9);
            INSERT INTO visit_records (visit_id, rabbit_id, device_id, start_at, duration_seconds)
                VALUES ('manual:1', 'aune', 'box', '2026-01-01', 30);
            INSERT INTO model_overlays VALUES ('frame', '{}');
        """)
        check_keys(db, APP_KEYS)


def test_query_snapshot_primary_keys(web):
    """Visits, alerts and uptime reject duplicate primary keys."""
    from visit_query import SNAPSHOT_SCHEMA

    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(SNAPSHOT_SCHEMA)
        db.executescript("""
            INSERT INTO visits (visit_id) VALUES ('manual:1');
            INSERT INTO alerts (kind) VALUES ('detector_inactive');
            INSERT INTO uptime (device_id, start_at) VALUES ('box', '2026-01-01');
        """)
        check_keys(db, QUERY_KEYS)


@pytest.mark.parametrize("sql", [
    "INSERT INTO visits (visit_id) VALUES ('fake')",
    "UPDATE visits SET duration_seconds = 0",
    "DELETE FROM visits",
    "REPLACE INTO visits (visit_id) VALUES ('fake')",
    "ALTER TABLE visits ADD COLUMN extra TEXT",
    "ALTER TABLE alerts RENAME TO renamed",
    "ALTER TABLE uptime DROP COLUMN state",
    "DROP TABLE visits",
    "CREATE TABLE extra (id INTEGER)",
    "CREATE TEMP TABLE extra (id INTEGER)",
    "CREATE INDEX extra ON visits (start_at)",
    "CREATE VIEW extra AS SELECT * FROM visits",
    "CREATE TRIGGER extra AFTER INSERT ON visits BEGIN DELETE FROM visits; END",
    "PRAGMA query_only = OFF",
    "PRAGMA writable_schema = ON",
    "UPDATE sqlite_schema SET sql = NULL",
    "ATTACH DATABASE ':memory:' AS extra",
    "VACUUM",
    "BEGIN",
    "WITH target AS (SELECT visit_id FROM visits) DELETE FROM visits WHERE visit_id IN target",
    "/* report */ UPDATE alerts SET severity = 'normal' RETURNING kind",
    "DELETE FROM uptime RETURNING device_id",
    "SELECT 1; DELETE FROM visits",
    "SELECT * FROM sqlite_schema",
    "SELECT * FROM app_settings",
])
def test_query_and_csv_reject_unsafe_sql(server, sql):
    """Blocked in preview and CSV"""
    with httpx.Client(base_url=server, trust_env=False) as client:
        preview = client.post("/api/visits/query", json={"sql": sql})
        export = client.post("/api/visits/query.csv", data={"sql": sql})
    for response in (preview, export):
        assert response.status_code == 400
        assert response.json()["detail"].startswith("Query could not run:")


def test_query_and_csv_allow_read_only_reports(web, server, jpeg):
    """Read-only reports work in the preview and CSV export."""
    web.store_upload(jpeg, "sample", "bunnycam-cam-1")
    visit = web.create_visit(web.VisitInput(
        rabbit_id="aune", device_id="bunnycam-cam-1",
        start_at=(datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(), duration_seconds=30,
    ))
    try:
        sql = """WITH totals AS (SELECT device_id, SUM(duration_seconds) AS seconds FROM visits GROUP BY device_id)
                 SELECT device_id, seconds FROM totals"""
        with httpx.Client(base_url=server, trust_env=False) as client:
            preview = client.post("/api/visits/query", json={"sql": sql})
            assert preview.json()["rows"] == [["bunnycam-cam-1", 30]]
            export = client.post("/api/visits/query.csv", data={"sql": sql})
            assert export.text.splitlines() == ["device_id,seconds", "bunnycam-cam-1,30"]
            for table in QUERY_KEYS:
                result = client.post("/api/visits/query", json={"sql": f"SELECT * FROM {table}"})
                assert result.status_code == 200
                assert set(QUERY_KEYS[table]) <= set(result.json()["columns"])
    finally:
        with closing(web.connect_db()) as db, db:
            db.execute("DELETE FROM visit_records WHERE visit_id = ?", (visit["visit_id"],))
