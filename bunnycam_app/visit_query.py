"""Run read-only queries against an isolated copy of the visit report."""
import math
import sqlite3
from contextlib import closing
from time import monotonic

COLUMNS = (
    "visit_id", "rabbit_id", "device_id", "start_at", "duration_seconds",
    "source", "frames",
)
SAFE_FUNCTIONS = {
    "abs", "avg", "cast", "coalesce", "count", "date", "datetime", "glob",
    "ifnull", "julianday", "length", "like", "lower", "max", "min", "nullif",
    "round", "strftime", "substr", "sum", "time", "total", "unixepoch", "upper",
}


def query_visits(visits, statement):
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("""CREATE TABLE visits (
            visit_id TEXT, rabbit_id TEXT, device_id TEXT, start_at TEXT,
            duration_seconds INTEGER, source TEXT, frames INTEGER
        )""")
        db.executemany(
            "INSERT INTO visits VALUES (?, ?, ?, ?, ?, ?, ?)",
            ([visit[column] for column in COLUMNS] for visit in visits),
        )
        db.execute("PRAGMA query_only = ON")
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 16384)
        db.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 80)
        db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
        db.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, 4000)

        def authorize(action, first, second, database, source):
            if action == sqlite3.SQLITE_SELECT:
                return sqlite3.SQLITE_OK
            if action == sqlite3.SQLITE_READ and first == "visits":
                return sqlite3.SQLITE_OK
            if action == sqlite3.SQLITE_FUNCTION and second in SAFE_FUNCTIONS:
                return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY

        db.set_authorizer(authorize)
        deadline = monotonic() + 0.3
        db.set_progress_handler(lambda: monotonic() > deadline, 500)
        cursor = db.execute(statement)
        if cursor.description is None:
            raise sqlite3.OperationalError("Enter a SELECT query.")
        records = cursor.fetchmany(201)

        def json_value(value):
            if isinstance(value, bytes):
                return value.hex()
            if isinstance(value, float) and not math.isfinite(value):
                return str(value)
            return value
        return {
            "columns": [column[0] for column in cursor.description],
            "rows": [[json_value(value) for value in row] for row in records[:200]],
            "truncated": len(records) > 200,
        }
