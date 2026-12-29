"""Run read-only queries against retained visits and current alerts."""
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
ALERT_COLUMNS = (
    "kind", "severity", "rabbit_id", "device_id", "visit_id", "capture_id",
    "observed_at", "elapsed_seconds", "threshold_seconds",
)
SAFE_FUNCTIONS = {
    "abs", "avg", "cast", "coalesce", "count", "date", "datetime", "dense_rank",
    "first_value", "glob", "ifnull", "julianday", "lag", "last_value", "lead",
    "length", "like", "lower", "max", "min", "nullif", "rank", "round",
    "row_number", "strftime", "substr", "sum", "time", "total", "unixepoch", "upper",
}


@contextmanager
def visit_cursor(visits, statement, seconds, alerts=()):
    statement = statement.strip()
    if statement.startswith("```"):
        lines = statement.splitlines()
        if len(lines) >= 3 and lines[0].strip().lower() in ("```", "```sql") and lines[-1].strip() == "```":
            statement = "\n".join(lines[1:-1])

    # The snapshot and SQLite sort storage stay on disk for large histories.
    with tempfile.TemporaryDirectory(prefix="bunnycam-query-") as directory:
        with closing(sqlite3.connect(Path(directory) / "visits.sqlite3")) as db, closing(visits):
            db.execute("PRAGMA temp_store = FILE")
            db.execute("""CREATE TABLE visits (
                visit_id TEXT, rabbit_id TEXT, device_id TEXT, start_at TEXT,
                duration_seconds INTEGER, source TEXT, frames INTEGER
            )""")
            db.executemany(
                "INSERT INTO visits VALUES (?, ?, ?, ?, ?, ?, ?)",
                ([visit[column] for column in COLUMNS] for visit in visits),
            )
            db.execute("""CREATE TABLE alerts (
                kind TEXT, severity TEXT, rabbit_id TEXT, device_id TEXT,
                visit_id TEXT, capture_id TEXT, observed_at TEXT,
                elapsed_seconds INTEGER, threshold_seconds INTEGER
            )""")
            db.executemany("INSERT INTO alerts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", alerts)
            db.commit()
            db.execute("PRAGMA query_only = ON")
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 16384)
            db.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 80)
            db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
            db.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, 4000)

            def authorize(action, first, second, database, source):
                if action == sqlite3.SQLITE_SELECT:
                    return sqlite3.SQLITE_OK
                if action == sqlite3.SQLITE_READ and first in ("visits", "alerts"):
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


def query_visits(visits, statement, alerts=()):
    with visit_cursor(visits, statement, seconds=3, alerts=alerts) as cursor:
        records = cursor.fetchmany(PREVIEW_ROWS + 1)
        return {
            "columns": [column[0] for column in cursor.description],
            "rows": [[json_value(value) for value in row] for row in records[:PREVIEW_ROWS]],
            "truncated": len(records) > PREVIEW_ROWS,
        }


def csv_value(value):
    value = json_value(value)
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def export_visits_csv(visits, statement, alerts=()):
    path = None
    try:
        with visit_cursor(visits, statement, seconds=60, alerts=alerts) as cursor:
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
