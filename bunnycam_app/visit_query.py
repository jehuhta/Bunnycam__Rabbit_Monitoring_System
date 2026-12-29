"""Run read-only queries against visits, alerts and camera uptime."""
import csv
import math
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from pathlib import Path
from time import monotonic

COLUMNS = (
    "visit_id", "rabbit_id", "device_id", "start_at", "duration_seconds",
    "source", "frames",
)
PREVIEW_ROWS = 300
UPTIME_COLUMNS = ("device_id", "state", "start_at", "end_at", "duration_seconds")
ALERT_COLUMNS = (
    "kind", "severity", "rabbit_id", "device_id", "visit_id", "capture_id",
    "observed_at", "elapsed_seconds", "threshold_seconds", "alert_id",
)
SAFE_FUNCTIONS = {
    "abs", "avg", "cast", "coalesce", "count", "date", "datetime", "dense_rank",
    "first_value", "glob", "ifnull", "julianday", "lag", "last_value", "lead",
    "length", "like", "lower", "max", "min", "nullif", "rank", "round",
    "row_number", "strftime", "substr", "sum", "time", "total", "unixepoch", "upper",
}

SNAPSHOT_SCHEMA = """
    CREATE TABLE visits (
        visit_id TEXT PRIMARY KEY NOT NULL, rabbit_id TEXT, device_id TEXT, start_at TEXT,
        duration_seconds INTEGER, source TEXT, frames INTEGER
    );
    CREATE TABLE alerts (
        kind TEXT, severity TEXT, rabbit_id TEXT, device_id TEXT,
        visit_id TEXT, capture_id TEXT, observed_at TEXT,
        elapsed_seconds INTEGER, threshold_seconds INTEGER, alert_id INTEGER PRIMARY KEY
    );
    CREATE TABLE uptime (
        device_id TEXT NOT NULL, state TEXT, start_at TEXT NOT NULL, end_at TEXT,
        duration_seconds INTEGER, PRIMARY KEY (device_id, start_at)
    );
"""


@contextmanager
def visit_cursor(visits, statement, seconds, alerts=(), uptime=()):
    statement = statement.strip()
    if statement.startswith("```"):
        lines = statement.splitlines()
        if len(lines) >= 3 and lines[0].strip().lower() in ("```", "```sql") and lines[-1].strip() == "```":
            statement = "\n".join(lines[1:-1])

    # The snapshot and SQLite sort storage stay on disk for large histories.
    with tempfile.TemporaryDirectory(prefix="bunnycam-query-") as directory:
        with closing(sqlite3.connect(Path(directory) / "visits.sqlite3")) as db, closing(visits):
            db.execute("PRAGMA temp_store = FILE")
            db.executescript(SNAPSHOT_SCHEMA)
            db.executemany(
                "INSERT INTO visits VALUES (?, ?, ?, ?, ?, ?, ?)",
                ([visit[column] for column in COLUMNS] for visit in visits),
            )
            db.executemany(
                """INSERT INTO alerts (kind, severity, rabbit_id, device_id, visit_id, capture_id,
                                       observed_at, elapsed_seconds, threshold_seconds)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""", alerts,
            )
            db.executemany("INSERT INTO uptime VALUES (?, ?, ?, ?, ?)", uptime)
            db.commit()
            # Populate the snapshot before enabling read-only mode. Apply the
            # authorizer and time limit only to the caller’s statement.
            db.execute("PRAGMA query_only = ON")
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 16384)
            db.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 80)
            db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
            db.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, 4000)

            def authorize(action, first, second, database, source):
                if action == sqlite3.SQLITE_SELECT:
                    return sqlite3.SQLITE_OK
                if action == sqlite3.SQLITE_READ and first in ("visits", "alerts", "uptime"):
                    return sqlite3.SQLITE_OK
                if action == sqlite3.SQLITE_FUNCTION and second in SAFE_FUNCTIONS:
                    return sqlite3.SQLITE_OK
                return sqlite3.SQLITE_DENY

            db.set_authorizer(authorize)
            deadline = monotonic() + seconds
            db.set_progress_handler(lambda: monotonic() > deadline, 500)
            cursor = db.execute(statement)
            if cursor.description is None:
                raise sqlite3.OperationalError("Enter a SELECT query.")
            yield cursor


def json_value(value):
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    return value


def query_visits(visits, statement, alerts=(), uptime=()):
    with visit_cursor(visits, statement, seconds=3, alerts=alerts, uptime=uptime) as cursor:
        # Fetch one extra row to distinguish an exact fit from a truncated preview.
        records = cursor.fetchmany(PREVIEW_ROWS + 1)
        return {
            "columns": [column[0] for column in cursor.description],
            "rows": [[json_value(value) for value in row] for row in records[:PREVIEW_ROWS]],
            "truncated": len(records) > PREVIEW_ROWS,
        }


def csv_value(value):
    value = json_value(value)
    # Prefix formula-like text so spreadsheet programs display it as a literal.
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def export_visits_csv(visits, statement, alerts=(), uptime=()):
    path = None
    try:
        with visit_cursor(visits, statement, seconds=60, alerts=alerts, uptime=uptime) as cursor:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", newline="", suffix=".csv", delete=False,
            ) as output:
                path = Path(output.name)
                writer = csv.writer(output)
                writer.writerow(csv_value(column[0]) for column in cursor.description)
                for row in cursor:
                    writer.writerow(csv_value(value) for value in row)
        return path
    except BaseException:
        if path is not None:
            path.unlink(missing_ok=True)
        raise
