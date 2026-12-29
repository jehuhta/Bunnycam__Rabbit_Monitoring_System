from __future__ import annotations

import os
import asyncio
import re
import secrets
import sqlite3
import io
import json
import hashlib
import math
import shutil
import tempfile
import zipfile
from contextlib import asynccontextmanager, closing, suppress
from datetime import datetime, time, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode
from urllib.request import Request as OutboundRequest, urlopen

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field
from visit_query import ALERT_COLUMNS, COLUMNS as VISIT_QUERY_COLUMNS, UPTIME_COLUMNS, export_visits_csv, query_visits
from starlette.background import BackgroundTask

from onnx_model import MAX_ONNX_BYTES, validate_onnx
from detector_models import (
    DEFAULT_SIGHTING_CONFIDENCE_PERCENT, MIN_SIGHTING_CONFIDENCE_PERCENT,
    approved_checkpoint, model_assignments, valid_model_filename,
)
from training_kit.config import DEVICES, MODELS, NUMBERS, OPTIMIZERS, training_config


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("BUNNYCAM_DATA_DIR", BASE_DIR / "data")).expanduser()
IMAGE_DIR = DATA_DIR / "images"
MODEL_DIR = DATA_DIR / "models"
DB_PATH = DATA_DIR / "bunnycam.sqlite3"
PILOT_HEARTBEAT = Path(os.environ.get("XDG_RUNTIME_DIR") or DATA_DIR) / "bunnycam-pilot-detector.json"
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_MODEL_BYTES = 1024 * 1024 * 1024
ID_PATTERN = re.compile(r"[^A-Za-z0-9_-]")
DEFAULT_CAMERAS = {
    "bunnycam-cam-1": "Box 1",
    "bunnycam-cam-2": "Box 2",
}
RABBIT_IDS = ("aune", "dippi")
DEFAULT_RABBIT_ALERTS = {
    "warning_color": "#f9e2af",
    "alert_color": "#f38ba8",
    "sleep_enabled": False,
    "sleep_start": "22:00",
    "sleep_end": "06:00",
    "rabbits": {
        "aune": {"warning_after_hours": 12, "alert_after_hours": 24},
        "dippi": {"warning_after_hours": 12, "alert_after_hours": 24},
    },
}
DEFAULT_SETTINGS = {
    "phone_alerts_enabled": True,
    "alert_priority": 5,
    "return_priority": 4,
    "summary_priority": 3,
    "sighting_confidence_percent": DEFAULT_SIGHTING_CONFIDENCE_PERCENT,
    "camera_stale_minutes": 3,
    "timezone": "Europe/Helsinki",
    "low_storage_percent": 15,
    "rabbit_alerts": DEFAULT_RABBIT_ALERTS,
    "image_retention": {"enabled": False, "days": 30, "discard_enabled": False},
}
DEFAULT_CAMERA_PROFILE = {
    "quiet_enabled": False,
    "quiet_start": "22:00",
    "quiet_end": "06:00",
    "brief_visit_seconds": 300,
    "extended_visit_seconds": 1200,
    "overstay_enabled": False,
    "overstay_visit_seconds": 1800,
    "preview_color_enabled": False,
    "preview_red_percent": 100,
    "preview_green_percent": 94,
    "preview_blue_percent": 106,
}

DATA_DIR.mkdir(parents=True, exist_ok=True)
IMAGE_DIR.mkdir(parents=True, exist_ok=True)
MODEL_DIR.mkdir(parents=True, exist_ok=True)

async def retention_worker() -> None:
    while True:
        try:
            await asyncio.to_thread(prune_expired_captures)
        except Exception:
            # Keep the web app available if storage cleanup encounters an error.
            pass
        await asyncio.sleep(3600)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Keep one idle connection open so short requests do not trigger a last-close checkpoint.
    with closing(connect_db(check_same_thread=False)) as wal_anchor:
        wal_anchor.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
        app.state.wal_anchor = wal_anchor
        task = asyncio.create_task(retention_worker())
        try:
            yield
        finally:
            app.state.wal_anchor = None
            cached_latest_sightings.cache_clear()
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


class CameraUploadOnly:
    """Keep the dashboard and API on the Pi's loopback interface."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        # Use the socket's local address, independent of Host and forwarded headers.
        server = scope.get("server")
        if scope["type"] == "http" and (not server or server[0] != "127.0.0.1"):
            if scope["method"] != "POST" or scope["path"] != "/upload":
                await Response(status_code=403)(scope, receive, send)
                return
        await self.app(scope, receive, send)


app = FastAPI(title="Bunnycam Dataset Builder", lifespan=lifespan)
app.add_middleware(CameraUploadOnly)
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


def connect_db(*, check_same_thread=True) -> sqlite3.Connection:
    db = sqlite3.connect(DB_PATH, timeout=10, check_same_thread=check_same_thread)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    # WAL + NORMAL avoids forcing the USB flash drive to sync on every small write.
    # SQLite remains consistent after a crash, though the newest commit can roll back on power loss.
    db.execute("PRAGMA synchronous = NORMAL")
    return db


# Hold the write lock from selection through deletion so a concurrent review
# cannot mark a frame for keeping while cleanup removes its image.
def prune_expired_captures() -> int:
    with closing(connect_db()) as db:
        db.execute("BEGIN IMMEDIATE")
        stored = db.execute(
            "SELECT setting_value FROM app_settings WHERE setting_key = 'image_retention'"
        ).fetchone()
        retention = json.loads(stored[0]) if stored else DEFAULT_SETTINGS["image_retention"]
        now = datetime.now(timezone.utc)
        expired = db.execute(
            """SELECT id, filename FROM captures
               WHERE (? AND review_state = 'new' AND received_at < ?)
                  OR (? AND review_state = 'discard' AND discarded_at <= ?)""",
            (retention["enabled"], (now - timedelta(days=retention["days"])).isoformat(timespec="seconds"),
             retention.get("discard_enabled", False), (now - timedelta(hours=8)).isoformat(timespec="seconds")),
        ).fetchall()
        removed = delete_capture_files(db, expired)
        db.commit()
    return removed


def delete_capture_files(db: sqlite3.Connection, captures: list[sqlite3.Row]) -> int:
    # Keep database rows for files we could not remove so cleanup can retry later.
    removed_ids = []
    for row in captures:
        filename = row["filename"]
        if Path(filename).name != filename:
            continue
        try:
            (IMAGE_DIR / filename).unlink(missing_ok=True)
        except OSError:
            continue
        removed_ids.append((row["id"],))
    db.executemany("DELETE FROM captures WHERE id = ?", removed_ids)
    return len(removed_ids)


def model_files() -> list[Path]:
    return sorted(
        (path for path in MODEL_DIR.iterdir() if valid_model_filename(path.name)
         and path.is_file() and not path.is_symlink()),
        key=lambda path: (path.name.casefold(), path.name),
    )


def model_entries() -> list[dict]:
    return [
        {"filename": model.name, "label": model.stem, "size_bytes": model.stat().st_size,
         "approved": approved_checkpoint(model.name, MODEL_DIR) is not None}
        for model in model_files()
    ]


def active_model_name() -> str | None:
    with closing(connect_db()) as db:
        row = db.execute(
            "SELECT setting_value FROM app_settings WHERE setting_key = 'active_model'"
        ).fetchone()
    if row is None:
        return None
    name = json.loads(row["setting_value"])
    return name if name and (MODEL_DIR / name).is_file() else None


def init_db() -> None:
    with closing(connect_db()) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute(
            """CREATE TABLE IF NOT EXISTS captures (
                id TEXT PRIMARY KEY NOT NULL,
                filename TEXT NOT NULL UNIQUE,
                device_id TEXT NOT NULL,
                image_type TEXT NOT NULL,
                received_at TEXT NOT NULL,
                review_state TEXT NOT NULL DEFAULT 'new'
                    CHECK (review_state IN ('new', 'keep', 'discard'))
            )"""
        )
        if "discarded_at" not in {row["name"] for row in db.execute("PRAGMA table_info(captures)")}:
            db.execute("ALTER TABLE captures ADD COLUMN discarded_at TEXT")
            db.execute(
                "UPDATE captures SET discarded_at = ? WHERE review_state = 'discard'",
                (datetime.now(timezone.utc).isoformat(timespec="seconds"),),
            )
        db.execute(
            "CREATE INDEX IF NOT EXISTS idx_captures_device_received "
            "ON captures(device_id, received_at DESC, id DESC)"
        )
        db.execute(
            """CREATE TABLE IF NOT EXISTS app_settings (
                setting_key TEXT PRIMARY KEY NOT NULL,
                setting_value TEXT NOT NULL
            )"""
        )
        db.execute(
            """CREATE TABLE IF NOT EXISTS notification_limits (
                scope TEXT PRIMARY KEY NOT NULL,
                next_allowed INTEGER NOT NULL
            )"""
        )
        db.execute(
            """CREATE TABLE IF NOT EXISTS annotation_sets (
                capture_id TEXT PRIMARY KEY NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(capture_id) REFERENCES captures(id) ON DELETE CASCADE
            )"""
        )
        db.execute(
            """CREATE TABLE IF NOT EXISTS annotations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                capture_id TEXT NOT NULL,
                class_id INTEGER NOT NULL CHECK(class_id IN (0, 1)),
                x_center REAL NOT NULL,
                y_center REAL NOT NULL,
                box_width REAL NOT NULL,
                box_height REAL NOT NULL,
                FOREIGN KEY(capture_id) REFERENCES captures(id) ON DELETE CASCADE
            )"""
        )
        db.execute(
            "CREATE INDEX IF NOT EXISTS idx_annotations_capture "
            "ON annotations(capture_id, id)"
        )
        db.execute(
            """CREATE TABLE IF NOT EXISTS rabbit_sightings (
                capture_id TEXT NOT NULL,
                rabbit_id TEXT NOT NULL CHECK (rabbit_id IN ('aune', 'dippi')),
                detected_at TEXT NOT NULL,
                confidence REAL NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
                PRIMARY KEY (capture_id, rabbit_id),
                FOREIGN KEY(capture_id) REFERENCES captures(id) ON DELETE CASCADE
            )"""
        )
        db.execute(
            """CREATE TABLE IF NOT EXISTS visit_records (
                visit_id TEXT PRIMARY KEY NOT NULL,
                rabbit_id TEXT NOT NULL CHECK (rabbit_id IN ('aune', 'dippi')),
                device_id TEXT NOT NULL,
                start_at TEXT NOT NULL,
                duration_seconds INTEGER NOT NULL CHECK (duration_seconds BETWEEN 0 AND 86400),
                hidden INTEGER NOT NULL DEFAULT 0 CHECK (hidden IN (0, 1))
            )"""
        )
        db.execute(
            """CREATE TABLE IF NOT EXISTS model_overlays (
                capture_id TEXT PRIMARY KEY NOT NULL REFERENCES captures(id) ON DELETE CASCADE,
                overlay TEXT NOT NULL
            )"""
        )
        db.execute(
            "CREATE INDEX IF NOT EXISTS idx_rabbit_sightings_latest "
            "ON rabbit_sightings(rabbit_id, detected_at DESC, capture_id DESC)"
        )
        # Older SQLite tables allow NULL in a text primary key. Protect existing
        # databases in place, without rebuilding captures and their foreign keys.
        for table, key in (
            ("captures", "id"), ("app_settings", "setting_key"), ("notification_limits", "scope"),
            ("annotation_sets", "capture_id"), ("visit_records", "visit_id"), ("model_overlays", "capture_id"),
        ):
            columns = db.execute(f"PRAGMA table_info({table})")
            if any(row["name"] == key and row["notnull"] for row in columns):
                continue
            for operation in ("INSERT", "UPDATE"):
                db.execute(f"""CREATE TRIGGER IF NOT EXISTS {table}_require_key_{operation}
                    BEFORE {operation} ON {table} WHEN NEW.{key} IS NULL
                    BEGIN SELECT RAISE(ABORT, 'Primary key cannot be NULL'); END""")
        db.execute(
            "INSERT OR IGNORE INTO app_settings VALUES ('ntfy_topic', ?)",
            (json.dumps("bunnycam-" + secrets.token_hex(16)),),
        )
        for key, value in DEFAULT_SETTINGS.items():
            db.execute(
                "INSERT OR IGNORE INTO app_settings (setting_key, setting_value) VALUES (?, ?)",
                (key, json.dumps(value)),
            )
        for device_id, label in DEFAULT_CAMERAS.items():
            db.execute(
                "INSERT OR IGNORE INTO app_settings (setting_key, setting_value) VALUES (?, ?)",
                (f"camera_label:{device_id}", json.dumps(label)),
            )
        db.commit()


init_db()


def get_settings() -> dict:
    with closing(connect_db()) as db:
        rows = db.execute("SELECT setting_key, setting_value FROM app_settings").fetchall()
    values = {row["setting_key"]: json.loads(row["setting_value"]) for row in rows}
    settings = {
        **DEFAULT_SETTINGS,
        **{
            key: value
            for key, value in values.items()
            if not key.startswith(("camera_label:", "camera_profile:", "notified_alert:"))
        },
    }
    labels = {device: values.get(f"camera_label:{device}", label) for device, label in DEFAULT_CAMERAS.items()}
    with closing(connect_db()) as db:
        discovered = db.execute("SELECT DISTINCT device_id FROM captures").fetchall()
    for row in discovered:
        device = row["device_id"]
        labels.setdefault(device, values.get(f"camera_label:{device}", device))
    profiles = {}
    for device in labels:
        stored_profile = values.get(f"camera_profile:{device}", {})
        # Older camera profiles stored visit thresholds in whole minutes.
        # Convert on read so the dashboard and alerts always receive seconds.
        if "brief_visit_minutes" in stored_profile:
            stored_profile = dict(stored_profile)
            stored_profile["brief_visit_seconds"] = int(stored_profile.pop("brief_visit_minutes")) * 60
        if "extended_visit_minutes" in stored_profile:
            stored_profile = dict(stored_profile)
            stored_profile["extended_visit_seconds"] = int(stored_profile.pop("extended_visit_minutes")) * 60
        profiles[device] = {
            **DEFAULT_CAMERA_PROFILE,
            **stored_profile,
        }
    alerts = dict(DEFAULT_RABBIT_ALERTS)
    alerts.update(values.get("rabbit_alerts", {}))
    saved_rabbits = values.get("rabbit_alerts", {}).get("rabbits", {})
    alerts["rabbits"] = {
        rabbit: {**DEFAULT_RABBIT_ALERTS["rabbits"][rabbit], **saved_rabbits.get(rabbit, {})}
        for rabbit in RABBIT_IDS
    }
    return {**settings, "rabbit_alerts": alerts, "camera_labels": labels, "camera_profiles": profiles}


def storage_status(low_percent: int) -> dict:
    usage = shutil.disk_usage(DATA_DIR)
    used_percent = round(usage.used * 100 / usage.total, 1) if usage.total else 0
    mount = DATA_DIR.resolve()
    source = "Unknown"
    filesystem = "Unknown"
    mount_path = str(mount)
    try:
        candidates = []
        for line in Path("/proc/mounts").read_text().splitlines():
            parts = line.split()
            if len(parts) < 3:
                continue
            unescape = lambda text: re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), text)
            mounted_at = Path(unescape(parts[1])).resolve()
            if mount == mounted_at or mounted_at in mount.parents:
                candidates.append((len(str(mounted_at)), parts[0], parts[2], str(mounted_at)))
        if candidates:
            _, source, filesystem, mount_path = max(candidates)
    except OSError:
        pass
    return {
        "total_bytes": usage.total,
        "used_bytes": usage.used,
        "free_bytes": usage.free,
        "used_percent": used_percent,
        "state": "low" if 100 - used_percent <= low_percent else "ok",
        "source": source,
        "filesystem": filesystem,
        "mount_path": mount_path,
        "usb_device": source.startswith("/dev/sd"),
    }


def camera_status(settings: dict) -> list[dict]:
    with closing(connect_db()) as db:
        rows = db.execute(
            """SELECT device_id, id, filename, image_type, received_at
               FROM captures
               WHERE id IN (
                   SELECT (
                       SELECT frame.id FROM captures AS frame
                       WHERE frame.device_id = devices.device_id
                       ORDER BY frame.received_at DESC, frame.id DESC LIMIT 1
                   )
                   FROM (SELECT DISTINCT device_id FROM captures) AS devices
               )
               ORDER BY device_id"""
        ).fetchall()
    latest = {row["device_id"]: row for row in rows}
    devices = dict(settings["camera_labels"])
    for device_id in latest:
        devices.setdefault(device_id, device_id)
    cards = []
    now = datetime.now(timezone.utc)
    for device_id, label in devices.items():
        capture = latest.get(device_id)
        age_seconds = None
        if capture:
            try:
                captured_at = datetime.fromisoformat(capture["received_at"].replace("Z", "+00:00"))
                if captured_at.tzinfo is None:
                    captured_at = captured_at.replace(tzinfo=timezone.utc)
                age_seconds = max(0, int((now - captured_at).total_seconds()))
            except ValueError:
                pass
        stale_after = settings["camera_stale_minutes"] * 60
        state = "unknown" if age_seconds is None else ("online" if age_seconds <= stale_after else "offline")
        cards.append({
            "device_id": device_id,
            "label": label,
            "state": state,
            "age_seconds": age_seconds,
            "latest_id": capture["id"] if capture else None,
            "latest_time": capture["received_at"] if capture else None,
            "image_type": capture["image_type"] if capture else None,
        })
    return cards


def camera_intervals(now, start=None):
    """Reconstruct camera availability from retained uploads and the configured timeout."""
    settings = get_settings()
    timeout = timedelta(minutes=settings["camera_stale_minutes"])
    with closing(connect_db()) as db:
        db.execute("BEGIN")
        for device in settings["camera_labels"]:
            # The last upload before the chart window establishes the state at its edge.
            since = start.isoformat() if start else ""
            if start:
                previous = db.execute(
                    """SELECT received_at FROM captures WHERE device_id = ? AND received_at < ?
                       ORDER BY received_at DESC LIMIT 1""", (device, since),
                ).fetchone()
                if previous:
                    since = previous["received_at"]
            rows = db.execute(
                """SELECT received_at FROM captures WHERE device_id = ? AND received_at >= ?
                   ORDER BY received_at""", (device, since),
            )
            online_start = expires = None
            for row in rows:
                try:
                    received = datetime.fromisoformat(row["received_at"].replace("Z", "+00:00"))
                except ValueError:
                    continue
                if received.tzinfo is None:
                    received = received.replace(tzinfo=timezone.utc)
                if received > now:
                    break
                if expires is None:
                    online_start = received
                elif received > expires:
                    yield device, "online", online_start, expires
                    yield device, "offline", expires, received
                    online_start = received
                expires = received + timeout
            if expires is not None:
                if online_start < now:
                    yield device, "online", online_start, min(expires, now)
                if expires < now:
                    yield device, "offline", expires, now


def uptime_rows():
    for device, state, begin, end in camera_intervals(datetime.now(timezone.utc)):
        yield device, state, begin.isoformat(), end.isoformat(), int((end - begin).total_seconds())


# Match the current detection against the previous two analyzed frames from
# this camera. An empty analysis uses up a slot. A skipped upload does not.
VISIT_WINDOW_SECONDS = 90
PREVIOUS_SIGHTING = f"""(
    SELECT previous.id
    FROM (
        SELECT frame.id, frame.received_at
        FROM captures frame
        WHERE frame.device_id = c.device_id
          AND (frame.received_at, frame.id) < (c.received_at, c.id)
          AND (EXISTS (SELECT 1 FROM model_overlays WHERE capture_id = frame.id)
               OR EXISTS (SELECT 1 FROM rabbit_sightings WHERE capture_id = frame.id))
        ORDER BY frame.received_at DESC, frame.id DESC
        LIMIT 2
    ) previous
    JOIN rabbit_sightings match ON match.capture_id = previous.id AND match.rabbit_id = rs.rabbit_id
    WHERE unixepoch(c.received_at) - unixepoch(previous.received_at) BETWEEN 0 AND {VISIT_WINDOW_SECONDS}
    ORDER BY previous.received_at DESC, previous.id DESC
    LIMIT 1
)"""


def latest_sightings():
    # Use the same reviewed visits as the chart, including manual corrections.
    latest = {}
    for visit in iter_sighting_visits(include_last_seen=True):
        rabbit = visit["rabbit_id"]
        end = visit["last_seen"]
        if rabbit not in latest or end > latest[rabbit]["last_seen"]:
            latest[rabbit] = visit
    return latest


@lru_cache(maxsize=1)
def cached_latest_sightings(version):
    return latest_sightings()


def rabbit_status(settings: dict) -> list[dict]:
    anchor = getattr(app.state, "wal_anchor", None)
    if anchor is None:
        # The standalone notification process runs without the web lifespan.
        latest = latest_sightings()
    else:
        # Compare data_version on the same connection across web requests.
        latest = cached_latest_sightings(anchor.execute("PRAGMA data_version").fetchone()[0])

    now = datetime.now(timezone.utc)
    alerts = settings["rabbit_alerts"]
    rabbits = []
    for rabbit_id in RABBIT_IDS:
        sighting = latest.get(rabbit_id)
        age_seconds = None
        if sighting:
            seen_at = sighting["last_seen"]
            age_seconds = max(0, int((now - seen_at).total_seconds()))
        # The dashboard shows elapsed time. Only the alert clock pauses during
        # quiet hours for the camera that last saw this rabbit.
        threshold_age = age_seconds
        device_id = sighting["device_id"] if sighting else None
        camera = settings["camera_profiles"].get(device_id, {})
        if threshold_age is not None and camera.get("quiet_enabled") and camera["quiet_start"] != camera["quiet_end"]:
            threshold_age = elapsed_outside_sleep(
                seen_at, now, camera["quiet_start"], camera["quiet_end"], ZoneInfo(settings["timezone"])
            )
        profile = alerts["rabbits"][rabbit_id]
        if age_seconds is None:
            state = "unknown"
        elif threshold_age >= profile["alert_after_hours"] * 3600:
            state = "alert"
        elif threshold_age >= profile["warning_after_hours"] * 3600:
            state = "warning"
        else:
            state = "normal"
        rabbits.append({
            "rabbit_id": rabbit_id,
            "label": rabbit_id.capitalize(),
            "age_seconds": age_seconds,
            "threshold_age_seconds": threshold_age,
            "capture_id": sighting["capture_id"] if sighting else None,
            "last_seen_at": seen_at.isoformat() if sighting else None,
            "device_id": device_id,
            "location": settings["camera_labels"].get(device_id, device_id) if device_id else None,
            "confidence": sighting["confidence"] if sighting else None,
            "state": state,
            "warning_after_hours": profile["warning_after_hours"],
            "alert_after_hours": profile["alert_after_hours"],
        })
    return rabbits


def elapsed_outside_sleep(seen_at: datetime, now: datetime, sleep_start: str, sleep_end: str, local_tz: ZoneInfo) -> int:
    """Return elapsed seconds excluding the configured local sleep window each day."""
    start_time = time.fromisoformat(sleep_start)
    end_time = time.fromisoformat(sleep_end)
    start_utc = seen_at.astimezone(timezone.utc)
    end_utc = now.astimezone(timezone.utc)
    paused_seconds = 0.0
    # An overnight quiet period may have started the day before the sighting.
    # Build each interval in local time and measure its overlap in UTC across DST changes.
    day = seen_at.astimezone(local_tz).date() - timedelta(days=1)
    last_day = now.astimezone(local_tz).date()
    while day <= last_day:
        quiet_start = datetime.combine(day, start_time, tzinfo=local_tz).astimezone(timezone.utc)
        quiet_end_day = day + timedelta(days=1 if end_time <= start_time else 0)
        quiet_end = datetime.combine(quiet_end_day, end_time, tzinfo=local_tz).astimezone(timezone.utc)
        overlap_start = max(start_utc, quiet_start)
        overlap_end = min(end_utc, quiet_end)
        if overlap_end > overlap_start:
            paused_seconds += (overlap_end - overlap_start).total_seconds()
        day += timedelta(days=1)
    return max(0, int((end_utc - start_utc).total_seconds() - paused_seconds))


def format_age(seconds: int | None) -> str:
    if seconds is None:
        return "No frames received"
    if seconds < 60:
        return f"{seconds}s ago"
    if seconds < 3600:
        return f"{seconds // 60}m ago"
    hours, minutes = divmod(seconds // 60, 60)
    return f"{hours}h {minutes}m ago"


def format_bytes(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def clean_tag(value: str | None, fallback: str) -> str:
    cleaned = ID_PATTERN.sub("", value or "")[:40]
    return cleaned or fallback


def image_path_for(capture_id: str) -> Path:
    with closing(connect_db()) as db:
        row = db.execute(
            "SELECT filename FROM captures WHERE id = ?", (capture_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Image not found")
    path = (IMAGE_DIR / row["filename"]).resolve()
    if path.parent != IMAGE_DIR.resolve() or not path.is_file():
        raise HTTPException(status_code=404, detail="Image file not found")
    return path


def capture_row(capture_id: str):
    with closing(connect_db()) as db:
        row = db.execute("SELECT * FROM captures WHERE id = ?", (capture_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Image not found")
    return row


@app.get("/", response_class=HTMLResponse)
@app.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request):
    settings = get_settings()
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "settings": settings,
            "cameras": camera_status(settings),
            "rabbits": rabbit_status(settings),
            "pilot_active": bool(pilot_detector_status()),
            "storage": storage_status(settings["low_storage_percent"]),
            "models": model_entries(),
            "active_model": active_model_name(),
            "format_age": format_age,
            "format_bytes": format_bytes,
        },
    )


class NotificationTest(BaseModel):
    kind: Literal["absence", "overstay", "return", "camera_offline", "camera_online"]
    rabbit: Literal["aune", "dippi"]
    device: str


def notification_retry_after(scope: str) -> int:
    """Reserve a 15-second slot across processes, or return the remaining wait."""
    with closing(connect_db()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        now = int(datetime.now(timezone.utc).timestamp() * 1000)
        row = db.execute(
            "SELECT next_allowed FROM notification_limits WHERE scope = ?", (scope,)
        ).fetchone()
        if row and row[0] > now:
            return math.ceil((row[0] - now) / 1000)
        db.execute(
            "INSERT INTO notification_limits VALUES (?, ?) "
            "ON CONFLICT(scope) DO UPDATE SET next_allowed = excluded.next_allowed",
            (scope, now + 15_000),
        )
        return 0


@app.post("/api/notifications/test")
def test_notification(payload: NotificationTest):
    settings = get_settings()
    profile = settings["camera_profiles"].get(payload.device)
    if profile is None:
        raise HTTPException(422, "Choose a known camera.")
    wait = notification_retry_after("test")
    if wait:
        raise HTTPException(429, f"Wait {wait}s before sending another test.", headers={"Retry-After": str(wait)})
    if payload.kind in ("camera_offline", "camera_online"):
        return notify_camera(settings, payload.device, online=payload.kind == "camera_online", test=True)
    rabbit = payload.rabbit.capitalize()
    if payload.kind == "return":
        return send_notification(settings, f"{rabbit} is back at the box.", test=True, recovered=True)
    if payload.kind == "overstay":
        box = settings["camera_labels"][payload.device]
        message = f"{rabbit} has been in {box} for {profile['overstay_visit_seconds']} seconds."
    else:
        hours = settings["rabbit_alerts"]["rabbits"][payload.rabbit]["alert_after_hours"]
        message = f"{rabbit} has reached the {hours}h alert for time since the last visit."
    return send_notification(settings, message, test=True)


def rabbit_visit_summary(name: str) -> str:
    rabbit_id = name.strip().casefold()
    if rabbit_id not in RABBIT_IDS:
        raise ValueError("Choose Aune or Dippi.")
    rabbit = next(item for item in rabbit_status(get_settings()) if item["rabbit_id"] == rabbit_id)
    if rabbit["age_seconds"] is None:
        return f"{rabbit['label']} has no recorded sightings yet."
    visits = (visit for visit in iter_sighting_visits() if visit["rabbit_id"] == rabbit_id)
    last = max(visits, key=lambda visit: visit["duration_seconds"] - visit["age_seconds"], default=None)
    duration = "unavailable"
    if last:
        hours, remainder = divmod(last["duration_seconds"], 3600)
        minutes, seconds = divmod(remainder, 60)
        duration = f"{hours}h {minutes}m {seconds}s" if hours else f"{minutes}m {seconds}s"
    elapsed = format_age(rabbit["age_seconds"])
    counted = format_age(rabbit["threshold_age_seconds"]).removesuffix(" ago")
    return (
        f"{rabbit['label']} was last seen {elapsed}. "
        f"{counted} counted toward the {rabbit['alert_after_hours']}h alert. "
        f"Last visit duration: {duration}."
    )


def send_missed_visit_alert(rabbit_id: str) -> dict:
    settings = get_settings()
    rabbit = next(item for item in rabbit_status(settings) if item["rabbit_id"] == rabbit_id)
    return notify_missed_visit(settings, rabbit)


def notify_missed_visit(settings: dict, rabbit: dict) -> dict:
    if rabbit["state"] != "alert":
        return {"sent": False, "state": rabbit["state"]}
    elapsed = format_age(rabbit["age_seconds"])
    counted = format_age(rabbit["threshold_age_seconds"]).removesuffix(" ago")
    message = (
        f"{rabbit['label']} was last seen {elapsed}. "
        f"{counted} counted toward the {rabbit['alert_after_hours']}h alert."
    )
    return {"sent": True, "message": message, **send_notification(settings, message, test=False)}


def notify_camera(settings: dict, device: str, *, online: bool, test: bool = False) -> dict:
    label = settings["camera_labels"][device]
    if online:
        message = f"{label} camera is back online. Uploads have resumed."
    else:
        minutes = settings["camera_stale_minutes"]
        message = f"{label} camera is offline. No uploads for over {minutes} min."
    return send_notification(settings, message, test=test, recovered=online, camera=True)


def send_notification(
    settings: dict, message: str, *, test: bool, reply: bool = False, recovered: bool = False,
    camera: bool = False,
) -> dict:
    topic = settings["ntfy_topic"]
    if not re.fullmatch(r"bunnycam-[0-9a-f]{32}", topic):
        raise HTTPException(500, "Invalid notification topic.")
    headers = {"Content-Type": "text/plain; charset=utf-8"}
    if camera:
        headers.update({
            "Title": "Bunnycam camera test" if test else "Bunnycam camera",
            "Tags": "camera,green_heart" if recovered else "camera,warning",
            "Priority": str(settings["return_priority" if recovered else "alert_priority"]),
            "Click": "https://bunnycam.org/" if recovered else "https://bunnycam.org/alerts",
        })
        if test:
            message = f"TEST: {message}"
    elif recovered:
        headers.update({
            "Title": "Bunnycam return test" if test else "Bunnycam update",
            "Tags": "rabbit,green_heart",
            "Priority": str(settings["return_priority"]),
            "Click": "https://bunnycam.org/",
        })
        if test:
            message = f"TEST: {message}"
    elif reply:
        headers["Priority"] = str(settings["summary_priority"])
        headers["Title"] = "Bunnycam visit summary"
        headers["Tags"] = "rabbit"
    else:
        headers.update({
            "Title": "Bunnycam test" if test else "Bunnycam alert",
            "Tags": "rabbit,rotating_light,police_car",
            "Priority": str(settings["alert_priority"]),
            "Click": "https://bunnycam.org/alerts",
        })
        message = f"{'TEST: ' if test else ''}{message} 🚓🚨"
    request = OutboundRequest(f"https://ntfy.sh/{topic}", data=message.encode(), headers=headers)
    try:
        with urlopen(request, timeout=8) as response:
            receipt = json.loads(response.read(16384))
    except HTTPError as exc:
        raise HTTPException(502, f"ntfy rejected the notification (HTTP {exc.code}).") from None
    except (ValueError, UnicodeError):
        raise HTTPException(502, "ntfy returned an unreadable response.") from None
    except (URLError, OSError):
        raise HTTPException(502, "Could not reach ntfy. Check the Pi’s internet connection.") from None
    if not isinstance(receipt, dict) or receipt.get("event") != "message" or receipt.get("topic") != topic:
        raise HTTPException(502, "ntfy did not confirm a message on this topic.")
    message_id = receipt.get("id")
    if not isinstance(message_id, str) or not message_id:
        raise HTTPException(502, "ntfy did not return a message ID.")
    return {"ok": True, "message_id": message_id}


def current_alerts():
    settings = get_settings()
    cameras = camera_status(settings)
    online = {camera["device_id"] for camera in cameras if camera["state"] == "online"}
    detector_active = bool(pilot_detector_status())
    profiles = settings["camera_profiles"]
    overstays = []
    if detector_active and any(profiles[device]["overstay_enabled"] for device in online):
        for visit in iter_sighting_visits(days=1, active_only=True):
            device = visit["device_id"]
            if device not in online or visit["source"] != "detected":
                continue
            profile = profiles[device]
            duration = visit["duration_seconds"]
            if not profile["overstay_enabled"] or duration < profile["overstay_visit_seconds"]:
                continue
            # Subtract the visit duration to measure time since its last confirmed frame.
            if visit["age_seconds"] - duration > settings["camera_stale_minutes"] * 60:
                continue
            overstays.append(visit)
    return {
        "settings": settings,
        "rabbits": [rabbit for rabbit in rabbit_status(settings) if rabbit["state"] in ("alert", "warning")],
        "overstays": overstays,
        "offline": [camera for camera in cameras if camera["state"] != "online"],
        "detector_active": detector_active,
    }


def alert_rows():
    issues = current_alerts()
    settings = issues["settings"]
    for rabbit in issues["rabbits"]:
        severity = rabbit["state"]
        yield (
            "missed_visit", severity, rabbit["rabbit_id"], rabbit["device_id"], None,
            rabbit["capture_id"], rabbit["last_seen_at"], rabbit["threshold_age_seconds"],
            rabbit[f"{severity}_after_hours"] * 3600,
        )
    for visit in issues["overstays"]:
        profile = settings["camera_profiles"][visit["device_id"]]
        yield (
            "overstay", "alert", visit["rabbit_id"], visit["device_id"], visit["visit_id"],
            visit["start_capture_id"], visit["start_at"], visit["duration_seconds"],
            profile["overstay_visit_seconds"],
        )
    for camera in issues["offline"]:
        kind = "camera_offline" if camera["latest_id"] else "no_frames"
        yield (
            kind, "warning", None, camera["device_id"], None, camera["latest_id"],
            camera["latest_time"], camera["age_seconds"], settings["camera_stale_minutes"] * 60,
        )
    if not issues["detector_active"]:
        yield ("detector_inactive", "warning", None, None, None, None, None, None, None)


@app.get("/alerts", response_class=HTMLResponse)
def alerts_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="alerts.html",
        context={**current_alerts(), "format_age": format_age},
    )


@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request):
    settings = get_settings()
    cameras = camera_status(settings)
    with closing(connect_db()) as db:
        default_model, assignments = model_assignments(db)
    camera_models = {
        device: assignments.get(device, default_model) for device in settings["camera_labels"]
    }
    return templates.TemplateResponse(
        request=request,
        name="settings.html",
        context={
            "settings": settings,
            "cameras": cameras,
            "storage": storage_status(settings["low_storage_percent"]),
            "models": model_entries(),
            "timezones": sorted(available_timezones() | {"UTC", settings["timezone"]}, key=lambda name: (name != "UTC", name)),
            "camera_models": camera_models,
            "format_bytes": format_bytes,
        },
    )


def capture_filters(request: Request) -> dict[str, str]:
    filters = {}
    formats = {"from_time": "%Y-%m-%dT%H:%M", "to_time": "%Y-%m-%dT%H:%M",
               "daily_from": "%H:%M", "daily_through": "%H:%M"}
    for key, fmt in formats.items():
        value = request.query_params.get(key, "")
        if not value:
            continue
        try:
            filters[key] = datetime.strptime(value, fmt).strftime(fmt)
        except ValueError:
            raise HTTPException(422, "Invalid capture date or time filter")
    if filters.get("from_time", "") > filters.get("to_time", "9999"):
        raise HTTPException(422, "From must be earlier than or equal to Through")
    for rabbit in RABBIT_IDS:
        limits = {}
        for bound in ("min", "max"):
            key = f"{rabbit}_{bound}"
            value = request.query_params.get(key, "")
            if not value:
                continue
            try:
                percent = float(value)
            except ValueError:
                raise HTTPException(422, "Confidence filters must be percentages from 0 to 100")
            if not 0 <= percent <= 100:
                raise HTTPException(422, "Confidence filters must be percentages from 0 to 100")
            filters[key] = value
            limits[bound] = percent
        if limits.get("min", 0) > limits.get("max", 100):
            raise HTTPException(422, f"{rabbit.capitalize()}'s minimum confidence exceeds its maximum")
    return filters


def capture_filter_conditions(
    filters: dict[str, str], capture_table: str = "captures",
) -> tuple[list[str], list[str | float]]:
    conditions: list[str] = []
    params: list[str | float] = []
    for key, operator in (("from_time", ">="), ("to_time", "<=")):
        if key in filters:
            conditions.append(f"capture_local_minute({capture_table}.received_at) {operator} ?")
            params.append(filters[key])
    start, end = filters.get("daily_from"), filters.get("daily_through")
    clock = f"substr(capture_local_minute({capture_table}.received_at), 12, 5)"
    # A daily range such as 22:00–06:00 covers both ends of each calendar day.
    if start and end and start > end:
        conditions.append(f"({clock} >= ? OR {clock} <= ?)")
        params.extend((start, end))
    else:
        if start:
            conditions.append(f"{clock} >= ?")
            params.append(start)
        if end:
            conditions.append(f"{clock} <= ?")
            params.append(end)
    # Use the detector’s diagnostic scores so reviewers can find low-confidence
    # frames that never qualified as sightings.
    score_conditions = []
    for rabbit in RABBIT_IDS:
        for bound, operator in (("min", ">="), ("max", "<=")):
            key = f"{rabbit}_{bound}"
            if key in filters:
                score_conditions.append(f"json_extract(overlay, '$.scores.{rabbit}') {operator} ?")
                params.append(float(filters[key]) / 100)
    if score_conditions:
        conditions.append(
            f"EXISTS (SELECT 1 FROM model_overlays WHERE capture_id = {capture_table}.id"
            f" AND {' AND '.join(score_conditions)})"
        )
    return conditions, params


def local_capture_minute(value: str, zone: ZoneInfo) -> str:
    timestamp = datetime.fromisoformat(value)
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return timestamp.astimezone(zone).strftime("%Y-%m-%dT%H:%M")


@app.get("/annotations", response_class=HTMLResponse)
@app.get("/images", response_class=HTMLResponse)
@app.get("/images/", response_class=HTMLResponse)
def annotation_queue(
    request: Request,
    state: str = Query(default="all", pattern="^(all|new|keep|discard)$"),
    device: str = Query(default="", max_length=100),
    page: int = Query(default=1, ge=1),
):
    time_filters = capture_filters(request)
    conditions, params = capture_filter_conditions(time_filters)
    if state != "all":
        conditions.append("review_state = ?")
        params.append(state)
    if device:
        conditions.append("device_id = ?")
        params.append(device)
    where_sql = f" WHERE {' AND '.join(conditions)}" if conditions else ""
    sql = f"SELECT * FROM captures{where_sql} ORDER BY received_at DESC, id DESC LIMIT ? OFFSET ?"

    settings = get_settings()
    zone = ZoneInfo(settings["timezone"])
    with closing(connect_db()) as db:
        db.create_function("capture_local_minute", 1, lambda value: local_capture_minute(value, zone), deterministic=True)
        # Count every review state under the same filters so the tabs show their
        # own totals even when the current page shows a single state.
        count_conditions, count_params = capture_filter_conditions(time_filters)
        if device:
            count_conditions.append("device_id = ?")
            count_params.append(device)
        count_filter = " WHERE " + " AND ".join(count_conditions) if count_conditions else ""
        counts = {
            row["review_state"]: row["count"]
            for row in db.execute(
                "SELECT review_state, COUNT(*) AS count FROM captures"
                f"{count_filter} GROUP BY review_state",
                count_params,
            ).fetchall()
        }
        page_size = 60
        total = sum(counts.values()) if state == "all" else counts.get(state, 0)
        page_count = max(1, (total + page_size - 1) // page_size)
        page = min(page, page_count)
        captures = db.execute(sql, (*params, page_size, (page - 1) * page_size)).fetchall()
        annotated_ids = {
            row["capture_id"]
            for row in db.execute("SELECT capture_id FROM annotation_sets").fetchall()
        }
        label_counts: dict[str, dict[int, int]] = {}
        for row in db.execute(
            "SELECT capture_id, class_id, COUNT(*) AS count FROM annotations GROUP BY capture_id, class_id"
        ).fetchall():
            label_counts.setdefault(row["capture_id"], {0: 0, 1: 0})[row["class_id"]] = row["count"]
        # An annotation set marks a reviewed frame. A set without boxes is a
        # deliberate negative example, while a kept frame without a set needs review.
        stats_sql = """SELECT
                COUNT(DISTINCT CASE WHEN a.capture_id IS NOT NULL THEN c.id END) AS reviewed_keep,
                COUNT(DISTINCT CASE WHEN n.class_id = 0 THEN c.id END) AS aune_images,
                COUNT(DISTINCT CASE WHEN n.class_id = 1 THEN c.id END) AS dippi_images,
                COUNT(DISTINCT CASE WHEN a.capture_id IS NOT NULL AND n.capture_id IS NULL THEN c.id END) AS empty_images,
                COUNT(DISTINCT CASE WHEN a.capture_id IS NULL THEN c.id END) AS unlabeled_keep
            FROM captures c
            LEFT JOIN annotation_sets a ON a.capture_id = c.id
            LEFT JOIN annotations n ON n.capture_id = c.id
            WHERE c.review_state = 'keep'"""
        stats_params: tuple[str, ...] = ()
        if device:
            stats_sql += " AND c.device_id = ?"
            stats_params = (device,)
        stats_conditions, time_params = capture_filter_conditions(time_filters, "c")
        for condition in stats_conditions:
            stats_sql += " AND " + condition
        stats_row = db.execute(stats_sql, (*stats_params, *time_params)).fetchone()
        dataset_stats = dict(stats_row)
        total_reviewed = dataset_stats["reviewed_keep"]
        for key in ("aune_images", "dippi_images", "empty_images"):
            dataset_stats[f"{key}_percent"] = round(dataset_stats[key] * 100 / total_reviewed, 1) if total_reviewed else 0
        overlays = {}
        for offset in range(0, len(captures), 500):
            ids = [row["id"] for row in captures[offset:offset + 500]]
            placeholders = ",".join("?" for _ in ids)
            for row in db.execute(
                f"SELECT capture_id, overlay FROM model_overlays WHERE capture_id IN ({placeholders})", ids
            ):
                overlays[row["capture_id"]] = json.loads(row["overlay"])
    captures = [
        {
            **dict(row),
            "annotated": row["id"] in annotated_ids,
            "aune_count": label_counts.get(row["id"], {}).get(0, 0),
            "dippi_count": label_counts.get(row["id"], {}).get(1, 0),
        }
        for row in captures
    ]

    cameras = camera_status(settings)

    page_filters = {"state": state, **time_filters}
    if device:
        page_filters["device"] = device
    page_query = urlencode(page_filters)
    preview_filter_ids = {
        device_id: f"annotation-color-{index}"
        for index, device_id in enumerate(settings["camera_profiles"], 1)
    }

    return templates.TemplateResponse(
        request=request,
        name="annotations.html",
        context={
            "captures": captures,
            "page": page,
            "page_count": page_count,
            "page_query": page_query,
            "state": state,
            "device": device,
            "counts": {key: counts.get(key, 0) for key in ("new", "keep", "discard")},
            "settings": settings,
            "preview_filter_ids": preview_filter_ids,
            "cameras": cameras,
            "dataset_stats": dataset_stats,
            "model_overlays": overlays,
            "time_filters": time_filters,
            "capture_clock": lambda value: local_capture_minute(value, zone).replace("T", " "),
            "time_query": urlencode(time_filters),
        },
    )


@app.get("/annotate/{capture_id}", response_class=HTMLResponse)
def annotate_page(
    request: Request,
    capture_id: str,
    state: str = Query(default="all", pattern="^(all|new|keep|discard)$"),
    device: str = Query(default="", max_length=100),
    page: int = Query(default=1, ge=1),
):
    capture = capture_row(capture_id)
    settings = get_settings()
    filters = capture_filters(request)
    conditions, params = capture_filter_conditions(filters)
    if state != "all":
        conditions.append("review_state = ?")
        params.append(state)
    if device:
        conditions.append("device_id = ?")
        params.append(device)
    where_sql = f" WHERE {' AND '.join(conditions)}" if conditions else ""
    zone = ZoneInfo(settings["timezone"])
    with closing(connect_db()) as db:
        db.create_function("capture_local_minute", 1, lambda value: local_capture_minute(value, zone), deterministic=True)
        ids = [
            row["id"] for row in db.execute(
                f"SELECT id FROM captures{where_sql} ORDER BY received_at DESC, id DESC", params
            )
        ]
        if capture_id not in ids:
            ids.append(capture_id)
        index = ids.index(capture_id)
        window_start = max(0, index - 8)
        window_ids = ids[window_start:index + 33]
        placeholders = ",".join("?" for _ in window_ids)
        frame_rows = {
            row["id"]: row for row in db.execute(
                f"""SELECT c.*, a.updated_at, m.overlay FROM captures c
                    LEFT JOIN annotation_sets a ON a.capture_id = c.id
                    LEFT JOIN model_overlays m ON m.capture_id = c.id
                    WHERE c.id IN ({placeholders})""", window_ids
            )
        }
        boxes = {id_: [] for id_ in window_ids}
        for row in db.execute(
            f"""SELECT capture_id, class_id, x_center, y_center, box_width AS width, box_height AS height
                FROM annotations WHERE capture_id IN ({placeholders}) ORDER BY id""", window_ids
        ):
            box = dict(row)
            boxes[box.pop("capture_id")].append(box)
    query = {"state": state, **filters}
    if device:
        query["device"] = device
    if page > 1:
        query["page"] = page
    query_string = urlencode(query)
    queue_url = f"/annotations?{query_string}"

    def frame_url(frame_id):
        return f"/annotate/{frame_id}?{query_string}"

    preview_filter_ids = {
        device_id: f"annotation-color-{profile_index}"
        for profile_index, device_id in enumerate(settings["camera_profiles"], 1)
    }
    frames = {}
    for position, frame_id in enumerate(window_ids, window_start):
        row = frame_rows.get(frame_id)
        if row is None:
            continue
        overlay = json.loads(row["overlay"]) if row["overlay"] else {}
        frames[frame_id] = {
            "id": frame_id,
            "url": frame_url(frame_id),
            "previous": frame_url(ids[position - 1]) if position else None,
            "next": frame_url(ids[position + 1]) if position + 1 < len(ids) else None,
            "caption": (
                f"{settings['camera_labels'].get(row['device_id'], row['device_id'])} · "
                f"Image {position + 1} of {len(ids)} · {row['received_at'].replace('T', ' ')} UTC"
            ),
            "boxes": boxes[frame_id],
            "annotated": row["updated_at"] is not None,
            "model_boxes": overlay.get("boxes", []),
            "review_state": row["review_state"],
            "preview_color_enabled": settings["camera_profiles"].get(row["device_id"], {}).get("preview_color_enabled", False),
            "preview_filter_id": preview_filter_ids.get(row["device_id"]),
        }
    if capture_id not in frames:
        raise HTTPException(404, "Image not found")
    batch = {"current": capture_id, "frames": frames, "state": state, "queue_url": queue_url}
    if request.query_params.get("frame_batch") == "1":
        return JSONResponse(batch)
    return templates.TemplateResponse(
        request=request,
        name="annotate.html",
        context={"capture": capture, "batch": batch, "settings": settings,
                 "preview_filter_ids": preview_filter_ids},
    )


@app.get("/api/captures/{capture_id}/annotations")
def read_annotations(capture_id: str):
    capture_row(capture_id)
    return annotation_data(capture_id)


def annotation_data(capture_id: str):
    with closing(connect_db()) as db:
        saved = db.execute(
            "SELECT updated_at FROM annotation_sets WHERE capture_id = ?", (capture_id,)
        ).fetchone()
        boxes = db.execute(
            "SELECT class_id, x_center, y_center, box_width, box_height "
            "FROM annotations WHERE capture_id = ? ORDER BY id",
            (capture_id,),
        ).fetchall()
    return {"annotated": saved is not None, "updated_at": saved["updated_at"] if saved else None, "boxes": [dict(box) for box in boxes]}


@app.put("/api/captures/{capture_id}/annotations")
async def save_annotations(capture_id: str, request: Request):
    try:
        payload = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail="Expected JSON annotation data")
    boxes = payload.get("boxes") if isinstance(payload, dict) else None
    if not isinstance(boxes, list) or len(boxes) > 100:
        raise HTTPException(status_code=422, detail="boxes must be a list with at most 100 entries")
    cleaned = []
    for box in boxes:
        if not isinstance(box, dict):
            raise HTTPException(status_code=422, detail="Each box must be an object")
        class_id = box.get("class_id")
        if type(class_id) is not int or class_id not in (0, 1):
            raise HTTPException(status_code=422, detail="class_id must be 0 (Aune) or 1 (Dippi)")
        try:
            coords = [float(box[key]) for key in ("x_center", "y_center", "width", "height")]
        except (KeyError, TypeError, ValueError):
            raise HTTPException(status_code=422, detail="Each box needs normalized center and size coordinates")
        if not all(math.isfinite(value) for value in coords):
            raise HTTPException(status_code=422, detail="Box coordinates must be finite numbers")
        x_center, y_center, width, height = coords
        if not (0 <= x_center <= 1 and 0 <= y_center <= 1 and 0 < width <= 1 and 0 < height <= 1):
            raise HTTPException(status_code=422, detail="Box coordinates must be normalized between 0 and 1")
        if x_center - width / 2 < 0 or x_center + width / 2 > 1 or y_center - height / 2 < 0 or y_center + height / 2 > 1:
            raise HTTPException(status_code=422, detail="Boxes must stay within the image")
        cleaned.append((capture_id, class_id, x_center, y_center, width, height))

    return await asyncio.to_thread(write_annotations, capture_id, cleaned)


def write_annotations(capture_id: str, cleaned: list[tuple]) -> dict:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with closing(connect_db()) as db:
        db.execute("BEGIN IMMEDIATE")
        capture = db.execute("SELECT 1 FROM captures WHERE id = ?", (capture_id,)).fetchone()
        if capture is None:
            raise HTTPException(404, "Image not found")
        # Each save replaces the full set of boxes. Even an empty save records
        # the review so the exporter can distinguish it from an untouched frame.
        db.execute("DELETE FROM annotations WHERE capture_id = ?", (capture_id,))
        db.executemany(
            "INSERT INTO annotations (capture_id, class_id, x_center, y_center, box_width, box_height) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            cleaned,
        )
        db.execute(
            "INSERT INTO annotation_sets (capture_id, updated_at) VALUES (?, ?) "
            "ON CONFLICT(capture_id) DO UPDATE SET updated_at=excluded.updated_at",
            (capture_id, now),
        )
        db.execute("UPDATE captures SET review_state = 'keep', discarded_at = NULL WHERE id = ?", (capture_id,))
        db.commit()
    return {"ok": True, "annotated": True, "box_count": len(cleaned), "updated_at": now}


def export_device_id(device: str) -> str:
    device_id = clean_tag(device, "")
    if not device_id or device_id != device:
        raise HTTPException(status_code=400, detail="Invalid camera ID")
    return device_id


@app.get("/datasets/train", response_class=HTMLResponse)
def train_model_page(request: Request, device: str = ""):
    cameras = get_settings()["camera_labels"]
    if device and export_device_id(device) not in cameras:
        raise HTTPException(404, "Camera not found")
    with closing(connect_db()) as db:
        counts = {
            row["device_id"]: row["count"]
            for row in db.execute(
                """SELECT c.device_id, COUNT(*) AS count
                   FROM captures c JOIN annotation_sets a ON a.capture_id = c.id
                   WHERE c.review_state = 'keep' GROUP BY c.device_id"""
            )
        }
    eligible = [camera_id for camera_id in cameras if counts.get(camera_id, 0) >= 2]
    selected = device if device in eligible else next(iter(eligible), None)
    return templates.TemplateResponse(
        request=request,
        name="train_model.html",
        context={
            "cameras": cameras,
            "eligible": eligible,
            "selected": selected,
            "models": MODELS,
            "devices": DEVICES,
            "numbers": NUMBERS,
            "optimizers": OPTIMIZERS,
            "defaults": training_config({}),
        },
    )


@app.get("/datasets/export")
def export_dataset(
    request: Request,
    device: str,
    kit: bool = False,
    platform: Literal["linux", "windows"] = "linux",
):
    device_id = export_device_id(device)
    config = None
    if kit:
        try:
            options = {
                key: value for key, value in request.query_params.items()
                if key not in {"device", "kit", "device_preference", "platform"}
            }
            options["device"] = request.query_params.get("device_preference", "auto")
            config = training_config(options)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
    with closing(connect_db()) as db:
        captures = db.execute(
            "SELECT c.* FROM captures c JOIN annotation_sets a ON a.capture_id = c.id "
            "WHERE c.device_id = ? AND c.review_state = 'keep' ORDER BY c.received_at, c.id",
            (device_id,),
        ).fetchall()
        label_rows = db.execute(
            "SELECT n.capture_id, n.class_id, n.x_center, n.y_center, n.box_width, n.box_height "
            "FROM annotations n JOIN annotation_sets a ON a.capture_id = n.capture_id "
            "JOIN captures c ON c.id = n.capture_id WHERE c.device_id = ? AND c.review_state = 'keep' ORDER BY n.id",
            (device_id,),
        ).fetchall()
    captures = [capture for capture in captures if (IMAGE_DIR / capture["filename"]).is_file()]
    if len(captures) < 2:
        raise HTTPException(status_code=409, detail="Keep at least two available, annotated frames from this camera before exporting")

    labels_by_capture: dict[str, list[str]] = {}
    for row in label_rows:
        labels_by_capture.setdefault(row["capture_id"], []).append(
            f"{row['class_id']} {row['x_center']:.6f} {row['y_center']:.6f} {row['box_width']:.6f} {row['box_height']:.6f}"
        )
    # Hash the capture ID to keep split assignments stable across exports.
    # For small datasets, move one frame if either split would be empty.
    splits = {"train": [], "val": []}
    for capture in captures:
        split = "val" if hashlib.sha256(capture["id"].encode()).digest()[0] % 5 == 0 else "train"
        splits[split].append(capture)
    if not splits["val"]:
        splits["val"].append(splits["train"].pop())
    if not splits["train"]:
        splits["train"].append(splits["val"].pop())

    if kit and not any(labels_by_capture.values()):
        raise HTTPException(409, "Label at least one rabbit before creating a training kit")
    # Swap one positive frame into training while preserving both split sizes.
    if kit and not any(labels_by_capture.get(frame["id"]) for frame in splits["train"]):
        positive = next(frame for frame in splits["val"] if labels_by_capture.get(frame["id"]))
        splits["val"].remove(positive)
        splits["val"].append(splits["train"].pop())
        splits["train"].append(positive)

    launcher = "launch_training.py" if platform == "windows" else "train.sh"
    launch_command = "py -3.12 launch_training.py" if platform == "windows" else "bash train.sh"
    desktop_requirement = (
        "Use 64-bit Python 3.10–3.13 on Windows. The example uses Python 3.12. "
        "Automatic uses the CPU build. Select NVIDIA GPU for CUDA 12.8 with a compatible driver.\n"
        if platform == "windows" else "Use Python 3 with venv support on Linux.\n"
    )
    temp = tempfile.NamedTemporaryFile(prefix="bunnycam-dataset-", suffix=".zip", delete=False)
    archive_path = temp.name
    temp.close()
    try:
        with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for split in ("train", "val"):
                archive.writestr(f"images/{split}/", "")
                archive.writestr(f"labels/{split}/", "")
            for split, split_captures in splits.items():
                for capture in split_captures:
                    source = IMAGE_DIR / capture["filename"]
                    base = Path(capture["filename"]).stem
                    archive.write(source, f"images/{split}/{base}.jpg")
                    label_text = "\n".join(labels_by_capture.get(capture["id"], []))
                    archive.writestr(f"labels/{split}/{base}.txt", label_text)
            archive.writestr(
                "dataset.yaml",
                "path: .\ntrain: images/train\nval: images/val\n"
                "names:\n  0: Aune\n  1: Dippi\nnc: 2\ntask: detect\n",
            )
            archive.write(BASE_DIR / "notebooks" / "train_bunnycam.ipynb", "train_bunnycam.ipynb")
            if config is not None:
                for name in (launcher, "train.py", "config.py", "requirements-training.txt"):
                    archive.write(BASE_DIR / "training_kit" / name, name)
                archive.writestr("training-config.json", json.dumps(config, indent=2) + "\n")
            empty_count = sum(not labels_by_capture.get(capture["id"]) for capture in captures)
            archive.writestr(
                "README.txt",
                f"Camera-specific Bunnycam dataset for {device_id}.\n"
                f"Images: {len(captures)} total; {len(splits['train'])} train; {len(splits['val'])} validation.\n"
                f"Frames with no rabbit boxes (negative examples): {empty_count}.\n"
                "Class IDs: 0 = Aune, 1 = Dippi. Empty label files are intentional negative examples.\n"
                "The split is deterministic by image ID; review it for near-duplicate frames before training.\n\n"
                + (
                    f"{desktop_requirement}Unzip the archive and run {launch_command} from the extracted folder.\n"
                    "Training outputs go under model/. The launcher asks before installing dependencies and offers to remove .venv after success.\n"
                    f'To reuse the workspace, run {launch_command} "path/to/newly-extracted-kit" from your original training folder.\n\n'
                    if kit else ""
                )
                + "Unzip the archive and open train_bunnycam.ipynb in Jupyter or VS Code. Run the cells in order.\n"
                "For command-line training from the extracted directory:\n"
                "yolo detect train model=yolo11n.pt data=dataset.yaml imgsz=640 epochs=100\n",
            )
    except Exception:
        Path(archive_path).unlink(missing_ok=True)
        raise
    export_kind = f"{platform}-training-kit" if kit else "dataset"
    return FileResponse(
        archive_path,
        media_type="application/zip",
        filename=f"bunnycam-{device_id}-{export_kind}.zip",
        background=BackgroundTask(os.unlink, archive_path),
    )


@app.get("/api/models")
def get_models():
    with closing(connect_db()) as db:
        default, assignments = model_assignments(db)
    return {
        "models": model_entries(),
        "active_model": default,
        "camera_models": {
            device: assignments.get(device, default) for device in get_settings()["camera_labels"]
        },
        "inference": "running" if pilot_detector_status() else "inactive",
    }


@app.put("/api/models/upload")
async def upload_model(request: Request, filename: str = Query()):
    if not valid_model_filename(filename):
        raise HTTPException(
            status_code=400,
            detail="Choose a file with a valid filename ending in .onnx or .pt.",
        )
    target = MODEL_DIR / filename
    if target.exists():
        raise HTTPException(status_code=409, detail="A model with that name already exists")
    is_onnx = target.suffix.lower() == ".onnx"
    upload_limit = MAX_ONNX_BYTES if is_onnx else MAX_MODEL_BYTES
    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit() and int(content_length) > upload_limit:
        raise HTTPException(status_code=413, detail="Model file exceeds the upload limit")

    temporary_path: Path | None = None
    total_bytes = 0
    try:
        with tempfile.NamedTemporaryFile(prefix=".model-upload-", suffix=".tmp", dir=MODEL_DIR, delete=False) as temp:
            temporary_path = Path(temp.name)
            async for chunk in request.stream():
                total_bytes += len(chunk)
                if total_bytes > upload_limit:
                    raise HTTPException(status_code=413, detail="Model file exceeds the upload limit")
                temp.write(chunk)
        if total_bytes == 0:
            raise HTTPException(status_code=400, detail="Uploaded model file is empty")
        if is_onnx:
            try:
                await asyncio.to_thread(validate_onnx, temporary_path)
            except ImportError as exc:
                raise HTTPException(503, "ONNX validation is unavailable on this server.") from exc
            except Exception as exc:
                raise HTTPException(422, "Use a fixed 640-pixel Bunnycam detection ONNX export with embedded weights.") from exc
        try:
            # Publish the complete file in one step. A concurrent upload with the same
            # name gets a conflict because a hard link cannot replace an existing target.
            os.link(temporary_path, target)
        except FileExistsError as exc:
            raise HTTPException(status_code=409, detail="A model with that name already exists") from exc
        return {"ok": True, "filename": filename, "size_bytes": total_bytes, "approved": approved_checkpoint(filename, MODEL_DIR) is not None}
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


@app.post("/api/models/active")
async def select_active_model(request: Request):
    try:
        payload = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail="Expected JSON model selection")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Expected a model selection object")
    filename = payload.get("filename") or None
    if filename is not None:
        if not valid_model_filename(filename):
            raise HTTPException(422, "Invalid model filename")
        if not (MODEL_DIR / filename).is_file():
            raise HTTPException(404, "Model file not found")
        if approved_checkpoint(filename, MODEL_DIR) is None:
            raise HTTPException(409, "This checkpoint needs approval on the Pi before it can run.")
    device = payload.get("device")
    setting_key = "active_model"
    if device is not None:
        if not isinstance(device, str) or device not in get_settings()["camera_labels"]:
            raise HTTPException(422, "Choose a known camera.")
        setting_key = f"camera_model:{device}"
    with closing(connect_db()) as db:
        db.execute(
            "INSERT INTO app_settings (setting_key, setting_value) VALUES (?, ?) "
            "ON CONFLICT(setting_key) DO UPDATE SET setting_value=excluded.setting_value",
            (setting_key, json.dumps(filename)),
        )
        db.commit()
    return {"ok": True, "active_model": filename, "device": device}


@app.post("/api/captures/cleanup")
def cleanup_captures(scope: Literal["unannotated-or-discarded", "all"], confirmed: bool = Body(embed=True)):
    if not confirmed:
        raise HTTPException(400, "Confirm the deletion before continuing")
    with closing(connect_db()) as db:
        db.execute("BEGIN IMMEDIATE")
        query = "SELECT c.id, c.filename FROM captures c"
        if scope == "unannotated-or-discarded":
            query += """ WHERE c.review_state = 'discard' OR NOT EXISTS (
                SELECT 1 FROM annotation_sets a WHERE a.capture_id = c.id
            )"""
        captures = db.execute(query).fetchall()
        removed = delete_capture_files(db, captures)
        db.commit()
    return {"removed": removed, "failed": len(captures) - removed}


@app.post("/api/settings")
async def save_settings(request: Request):
    try:
        payload = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail="Expected JSON settings")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Expected a settings object")

    updated = {}
    bounds = {
        "camera_stale_minutes": (1, 1440),
        "sighting_confidence_percent": (MIN_SIGHTING_CONFIDENCE_PERCENT, 100),
        "alert_priority": (1, 5),
        "return_priority": (1, 5),
        "summary_priority": (1, 5),
        "low_storage_percent": (1, 50),
    }
    for key, (low, high) in bounds.items():
        if key in payload:
            value = payload[key]
            if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                raise HTTPException(status_code=422, detail=f"{key} must be between {low} and {high}")
            updated[key] = value

    if "phone_alerts_enabled" in payload:
        if not isinstance(payload["phone_alerts_enabled"], bool):
            raise HTTPException(422, "Phone alerts must be enabled or disabled.")
        updated["phone_alerts_enabled"] = payload["phone_alerts_enabled"]

    if "timezone" in payload:
        zone_name = payload["timezone"]
        try:
            if not isinstance(zone_name, str) or not zone_name or len(zone_name) > 100:
                raise ValueError
            ZoneInfo(zone_name)
        except (ValueError, ZoneInfoNotFoundError):
            raise HTTPException(422, "Enter a timezone such as Europe/Helsinki or UTC")
        updated["timezone"] = zone_name

    current = get_settings()
    retention_payload = payload.get("image_retention")
    if retention_payload is not None:
        if not isinstance(retention_payload, dict):
            raise HTTPException(status_code=422, detail="image_retention must be an object")
        retention = dict(current["image_retention"])
        if "enabled" in retention_payload:
            if not isinstance(retention_payload["enabled"], bool):
                raise HTTPException(status_code=422, detail="image retention enabled must be true or false")
            retention["enabled"] = retention_payload["enabled"]
        if "discard_enabled" in retention_payload:
            if not isinstance(retention_payload["discard_enabled"], bool):
                raise HTTPException(status_code=422, detail="Discard cleanup must be true or false")
            retention["discard_enabled"] = retention_payload["discard_enabled"]
        if "days" in retention_payload:
            days = retention_payload["days"]
            if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 3650:
                raise HTTPException(status_code=422, detail="Image retention days must be between 1 and 3650")
            retention["days"] = days
        updated["image_retention"] = retention

    profiles = payload.get("camera_profiles", {})
    if not isinstance(profiles, dict):
        raise HTTPException(status_code=422, detail="camera_profiles must be an object")
    for device_id, profile in profiles.items():
        if device_id not in current["camera_profiles"] or not isinstance(profile, dict):
            raise HTTPException(status_code=422, detail="Settings must belong to a known camera")
        clean_profile = {}
        for key in ("quiet_enabled", "preview_color_enabled"):
            if key in profile:
                if not isinstance(profile[key], bool):
                    raise HTTPException(status_code=422, detail=f"{key} must be true or false")
                clean_profile[key] = profile[key]
        for key in ("quiet_start", "quiet_end"):
            if key in profile:
                value = profile[key]
                if not isinstance(value, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
                    raise HTTPException(status_code=422, detail=f"{key} must be a 24-hour time")
                clean_profile[key] = value
        if "overstay_enabled" in profile:
            if not isinstance(profile["overstay_enabled"], bool):
                raise HTTPException(status_code=422, detail="overstay_enabled must be true or false")
            clean_profile["overstay_enabled"] = profile["overstay_enabled"]
        for key, low, high in (
            ("brief_visit_seconds", 1, 3600),
            ("extended_visit_seconds", 2, 7200),
            ("overstay_visit_seconds", 3, 14400),
            ("preview_red_percent", 50, 150),
            ("preview_green_percent", 50, 150),
            ("preview_blue_percent", 50, 150),
        ):
            if key in profile:
                value = profile[key]
                if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                    raise HTTPException(status_code=422, detail=f"{key} must be between {low} and {high}")
                clean_profile[key] = value
        merged = {**current["camera_profiles"][device_id], **clean_profile}
        if merged["extended_visit_seconds"] <= merged["brief_visit_seconds"]:
            raise HTTPException(status_code=422, detail="Extended visit must be longer than a brief visit")
        if merged["overstay_enabled"] and merged["overstay_visit_seconds"] <= merged["extended_visit_seconds"]:
            raise HTTPException(status_code=422, detail="Overstay threshold must be longer than an extended visit")
        updated[f"camera_profile:{device_id}"] = merged

    labels = payload.get("camera_labels", {})
    if not isinstance(labels, dict):
        raise HTTPException(status_code=422, detail="camera_labels must be an object")
    for device_id, label in labels.items():
        if device_id not in current["camera_labels"] or not isinstance(label, str) or not 1 <= len(label.strip()) <= 40:
            raise HTTPException(status_code=422, detail="Camera labels must name a known camera and be 1–40 characters")
        updated[f"camera_label:{device_id}"] = label.strip()

    alert_payload = payload.get("rabbit_alerts")
    if alert_payload is not None:
        if not isinstance(alert_payload, dict):
            raise HTTPException(status_code=422, detail="rabbit_alerts must be an object")
        alerts = dict(current["rabbit_alerts"])
        for key in ("warning_color", "alert_color"):
            if key in alert_payload:
                value = alert_payload[key]
                if not isinstance(value, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", value):
                    raise HTTPException(status_code=422, detail=f"{key} must be a six-digit hex color")
                alerts[key] = value.lower()
        for key in ("sleep_enabled",):
            if key in alert_payload:
                if not isinstance(alert_payload[key], bool):
                    raise HTTPException(status_code=422, detail=f"{key} must be true or false")
                alerts[key] = alert_payload[key]
        for key in ("sleep_start", "sleep_end"):
            if key in alert_payload:
                value = alert_payload[key]
                if not isinstance(value, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
                    raise HTTPException(status_code=422, detail=f"{key} must be a 24-hour time")
                alerts[key] = value
        if alerts["sleep_enabled"] and alerts["sleep_start"] == alerts["sleep_end"]:
            raise HTTPException(status_code=422, detail="Sleep start and end times must be different")

        rabbit_profiles = alert_payload.get("rabbits", {})
        if not isinstance(rabbit_profiles, dict):
            raise HTTPException(status_code=422, detail="rabbit_alerts.rabbits must be an object")
        merged_profiles = dict(alerts["rabbits"])
        for rabbit_id, profile in rabbit_profiles.items():
            if rabbit_id not in RABBIT_IDS or not isinstance(profile, dict):
                raise HTTPException(status_code=422, detail="Alert settings must belong to Aune or Dippi")
            merged = dict(merged_profiles[rabbit_id])
            for key in ("warning_after_hours", "alert_after_hours"):
                if key in profile:
                    value = profile[key]
                    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 720:
                        raise HTTPException(status_code=422, detail=f"{key} must be between 1 and 720 hours")
                    merged[key] = value
            if merged["alert_after_hours"] <= merged["warning_after_hours"]:
                raise HTTPException(status_code=422, detail="Alert duration must be longer than warning duration")
            merged_profiles[rabbit_id] = merged
        alerts["rabbits"] = merged_profiles
        updated["rabbit_alerts"] = alerts

    with closing(connect_db()) as db:
        db.executemany(
            "INSERT INTO app_settings (setting_key, setting_value) VALUES (?, ?) "
            "ON CONFLICT(setting_key) DO UPDATE SET setting_value=excluded.setting_value",
            [(key, json.dumps(value)) for key, value in updated.items()],
        )
        db.commit()
    removed = await asyncio.to_thread(prune_expired_captures)
    return {"ok": True, "settings": get_settings(), "expired_images_removed": removed}


def pilot_detector_status() -> dict:
    try:
        heartbeat = json.loads(PILOT_HEARTBEAT.read_text())
        age = datetime.now(timezone.utc).timestamp() - heartbeat["updated"]
        if heartbeat["active"] is True and 0 <= age < 45:
            return heartbeat
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {}


@app.get("/api/status")
def status():
    settings = get_settings()
    pilot = pilot_detector_status()
    return {
        "cameras": camera_status(settings),
        "rabbits": rabbit_status(settings),
        "storage": storage_status(settings["low_storage_percent"]),
        "rabbit_detection": "pilot" if pilot else "inactive",
        "pilot_frames": pilot.get("frames", {}),
    }


@app.get("/views", response_class=HTMLResponse)
def views(request: Request):
    settings = get_settings()
    today = datetime.now(ZoneInfo(settings["timezone"])).date()
    return templates.TemplateResponse(
        request=request,
        name="views.html",
        context={
            "timezone": settings["timezone"],
            "today": today.isoformat(),
            "oldest": (today - timedelta(days=29)).isoformat(),
            "yesterday": (today - timedelta(days=1)).isoformat(),
            "cameras": settings["camera_labels"],
        },
    )


@app.get("/api/sighting-visits")
def sighting_visits(include_uptime: bool = False):
    visits = sorted(iter_sighting_visits(days=30), key=lambda visit: visit["age_seconds"], reverse=True)
    result = {"visits": visits, "days": 30, "decay_seconds": 90}
    if include_uptime:
        now = datetime.now(timezone.utc)
        start = now - timedelta(hours=24)
        result["offline"] = [
            {"device_id": device, "start_age": (now - max(begin, start)).total_seconds(),
             "end_age": (now - end).total_seconds()}
            for device, state, begin, end in camera_intervals(now, start)
            if state == "offline" and end > start
        ]
    return result


def iter_sighting_visits(days: int | None = None, *, active_only: bool = False, include_last_seen: bool = False):
    """Estimate visits in order from camera detections and apply user records."""
    decay_seconds = 90
    exit_level = math.exp(-1)
    zone = ZoneInfo(get_settings()["timezone"])
    now = datetime.now(timezone.utc)
    start_limit = now - timedelta(days=days) if days is not None else None
    cutoff = start_limit.isoformat(timespec="seconds") if start_limit else ""
    with closing(connect_db()) as db:
        db.execute("BEGIN")
        rows = db.execute(
            f"""SELECT c.id AS capture_id, c.device_id, c.received_at, r.rabbit_id, rs.confidence,
                      CASE WHEN rs.confidence IS NOT NULL THEN {PREVIOUS_SIGHTING} END AS previous_id,
                      json_extract(m.overlay, '$.scores.' || r.rabbit_id) AS score,
                      json_extract(m.overlay, '$.sighting_threshold') AS threshold
               FROM captures c
               CROSS JOIN (SELECT 'aune' AS rabbit_id UNION ALL SELECT 'dippi') r
               LEFT JOIN model_overlays m ON m.capture_id = c.id
               LEFT JOIN rabbit_sightings rs ON rs.capture_id = c.id AND rs.rabbit_id = r.rabbit_id
               WHERE c.received_at >= ? AND (m.capture_id IS NOT NULL OR rs.capture_id IS NOT NULL)
               ORDER BY c.received_at, c.id, r.rabbit_id""",
            (cutoff,),
        )

        # Track each camera and rabbit independently. A pending sighting needs a
        # second match before it can start a visit, backdated to the first frame.
        applied_records = set()
        active = {}
        pending = {}

        # The first capture and rabbit identify the visit even as its duration
        # grows. Look up any correction or deletion using that stable ID.
        def finish(key):
            visit = active.pop(key)
            local_start = visit["start"].astimezone(zone)
            original = {
                "visit_id": f"detected:{visit['start_capture_id']}:{key[1]}",
                "source": "detected",
                "rabbit_id": key[1],
                "device_id": key[0],
                "start_at": local_start.isoformat(),
                "start_capture_id": visit["start_capture_id"],
                "time_label": local_start.strftime("%Y-%m-%d %H:%M"),
                "age_seconds": max(0, int((now - visit["start"]).total_seconds())),
                "duration_seconds": int((visit["end"] - visit["start"]).total_seconds()),
                "frames": visit["frames"],
            }
            record = db.execute("SELECT * FROM visit_records WHERE visit_id = ?", (original["visit_id"],)).fetchone()
            if record is None:
                if include_last_seen:
                    original.update(last_seen=visit["end"], capture_id=visit["last_capture_id"],
                                    confidence=visit["confidence"])
                return original
            applied_records.add(record["visit_id"])
            return record_visit(record, original)

        def record_visit(record, original=None):
            started = datetime.fromisoformat(record["start_at"])
            if record["hidden"] or (start_limit is not None and started < start_limit):
                return None
            original = original or {}
            local_start = started.astimezone(zone)
            result = {
                "visit_id": record["visit_id"],
                "source": "manual" if record["visit_id"].startswith("manual:") else "corrected",
                "rabbit_id": record["rabbit_id"],
                "device_id": record["device_id"],
                "start_at": local_start.isoformat(),
                "time_label": local_start.strftime("%Y-%m-%d %H:%M"),
                "age_seconds": max(0, int((now - started).total_seconds())),
                "duration_seconds": record["duration_seconds"],
                "frames": original.get("frames", 0),
                "start_capture_id": original.get("start_capture_id"),
            }
            if include_last_seen:
                result.update(last_seen=started.astimezone(timezone.utc) + timedelta(seconds=record["duration_seconds"]),
                              capture_id=None, confidence=None)
            return result

        for row in rows:
            observed = datetime.fromisoformat(row["received_at"].replace("Z", "+00:00"))
            if observed.tzinfo is None:
                observed = observed.replace(tzinfo=timezone.utc)
            key = (row["device_id"], row["rabbit_id"])
            visit = active.get(key)
            confirmed = row["confidence"] is not None
            if visit is None:
                if confirmed:
                    first = pending.get(key)
                    if first is None or first[0] != row["previous_id"]:
                        pending[key] = (row["capture_id"], observed)
                        continue
                    del pending[key]
                    active[key] = {
                        "start": first[1], "start_capture_id": first[0],
                        "end": observed, "last_frame": observed, "frames": 2, "level": 1.0,
                        "last_capture_id": row["capture_id"], "confidence": row["confidence"],
                    }
                continue

            # A single analyzed frame represents at most one normal camera interval.
            # Unanalyzed time during an outage cannot count toward an exit.
            elapsed = min(30, max(0, (observed - visit["last_frame"]).total_seconds()))
            visit["last_frame"] = observed
            threshold = row["threshold"]
            # A weak score can slow the decay of an active visit. Use the threshold
            # recorded with this frame so later settings changes preserve its meaning.
            evidence = min(1.0, (row["score"] or 0) / threshold) if threshold else 0
            # Only a matched pair extends the recorded duration. An isolated hit
            # can seed the next visit if the current one expires on this frame.
            if confirmed and row["previous_id"] is not None:
                # Count a pending detection only once its partner confirms it.
                extra = 1 if row["previous_id"] == visit["last_capture_id"] else 2
                visit.update(end=observed, frames=visit["frames"] + extra, level=1.0,
                             last_capture_id=row["capture_id"], confidence=row["confidence"])
            else:
                if confirmed:
                    evidence = 0
                visit["level"] = max(evidence, visit["level"] * math.exp(-elapsed / decay_seconds))
                if visit["level"] <= exit_level + 1e-9:
                    finished = finish(key)
                    if confirmed:
                        pending[key] = (row["capture_id"], observed)
                    if finished is not None and not active_only:
                        yield finished

        # These visits reached the end of the analyzed frames without an exit.
        # The overstay check uses only this group and separately checks freshness.
        for key in tuple(active):
            finished = finish(key)
            if finished is not None:
                yield finished
        if active_only:
            return
        # Include manual visits and corrections whose original frames have expired.
        # Skip records already applied to a detected visit above.
        for record in db.execute("SELECT * FROM visit_records WHERE hidden = 0 AND start_at >= ?", (cutoff,)):
            if record["visit_id"] not in applied_records:
                result = record_visit(record)
                if result is not None:
                    yield result


class VisitInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rabbit_id: Literal["aune", "dippi"]
    device_id: str = Field(min_length=1, max_length=100)
    start_at: str = Field(min_length=16, max_length=40)
    duration_seconds: int = Field(strict=True, ge=0, le=86400)


class VisitSqlInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sql: str = Field(min_length=1, max_length=4000)


@app.get("/visits", response_class=HTMLResponse)
def visit_records_page(request: Request):
    settings = get_settings()
    return templates.TemplateResponse(
        request=request,
        name="visit_records.html",
        context={
            "timezone": settings["timezone"],
            "cameras": settings["camera_labels"],
            "columns": VISIT_QUERY_COLUMNS,
            "alert_columns": ALERT_COLUMNS,
            "uptime_columns": UPTIME_COLUMNS,
        },
    )


def visit_values(payload: VisitInput):
    settings = get_settings()
    if payload.device_id not in settings["camera_labels"]:
        raise HTTPException(422, "Choose a known box.")
    try:
        started = datetime.fromisoformat(payload.start_at)
        if started.tzinfo is None:
            zone = ZoneInfo(settings["timezone"])
            local = started
            started = started.replace(tzinfo=zone)
            # A clock change can skip local times. A UTC round trip exposes that gap.
            if started.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None) != local:
                raise ValueError("Nonexistent local time")
        started = started.astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise HTTPException(422, "Enter a valid local start date and time.") from exc
    now = datetime.now(timezone.utc)
    if started < now - timedelta(days=30):
        raise HTTPException(422, "Choose a start within the last 30 days.")
    if started > now - timedelta(seconds=payload.duration_seconds):
        raise HTTPException(422, "The visit must have ended by now.")
    return payload.rabbit_id, payload.device_id, started.isoformat(timespec="seconds"), payload.duration_seconds


@app.post("/api/visits", status_code=201)
def create_visit(payload: VisitInput):
    values = visit_values(payload)
    visit_id = f"manual:{secrets.token_hex(12)}"
    with closing(connect_db()) as db, db:
        db.execute(
            "INSERT INTO visit_records (visit_id, rabbit_id, device_id, start_at, duration_seconds) "
            "VALUES (?, ?, ?, ?, ?)", (visit_id, *values),
        )
    return {"visit_id": visit_id}


def current_visit(visit_id: str):
    for visit in sighting_visits()["visits"]:
        if visit["visit_id"] == visit_id:
            return visit
    raise HTTPException(404, "Visit not found. Refresh the list and try again.")


@app.put("/api/visits/{visit_id}")
def edit_visit(visit_id: str, payload: VisitInput):
    current_visit(visit_id)
    values = visit_values(payload)
    with closing(connect_db()) as db, db:
        cursor = db.execute(
            """INSERT INTO visit_records (visit_id, rabbit_id, device_id, start_at, duration_seconds)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(visit_id) DO UPDATE SET rabbit_id=excluded.rabbit_id,
                   device_id=excluded.device_id, start_at=excluded.start_at,
                   duration_seconds=excluded.duration_seconds
               WHERE visit_records.hidden = 0""", (visit_id, *values),
        )
        if not cursor.rowcount:
            raise HTTPException(409, "This visit was already deleted.")
    return {"ok": True}


@app.delete("/api/visits/{visit_id}")
def delete_visit(visit_id: str):
    # Keep a hidden record so the next scan of the same frames respects the deletion.
    visit = current_visit(visit_id)
    with closing(connect_db()) as db, db:
        db.execute(
            """INSERT INTO visit_records (visit_id, rabbit_id, device_id, start_at, duration_seconds, hidden)
               VALUES (?, ?, ?, ?, ?, 1)
               ON CONFLICT(visit_id) DO UPDATE SET hidden=1""",
            (visit_id, visit["rabbit_id"], visit["device_id"],
             datetime.fromisoformat(visit["start_at"]).astimezone(timezone.utc).isoformat(),
             min(86400, visit["duration_seconds"])),
        )
    return {"ok": True}


@app.post("/api/visits/query")
def visit_sql(payload: VisitSqlInput):
    try:
        return query_visits(iter_sighting_visits(), payload.sql, alert_rows(), uptime_rows())
    except (sqlite3.Error, OverflowError, UnicodeError) as exc:
        raise HTTPException(400, f"Query could not run: {exc}") from exc


@app.post("/api/visits/query.csv")
async def visit_sql_csv(request: Request):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 50000:
            raise HTTPException(413, "Query form is too large.")
        body.extend(chunk)
    try:
        fields = parse_qs(body.decode("utf-8"), max_num_fields=4)
        sql, = fields.get("sql", [])
        if not sql.strip() or len(sql) > 4000:
            raise ValueError
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(422, "Enter one SELECT query up to 4000 characters.") from exc

    try:
        path = await asyncio.to_thread(export_visits_csv, iter_sighting_visits(), sql, alert_rows(), uptime_rows())
    except (sqlite3.Error, OverflowError, UnicodeError) as exc:
        raise HTTPException(400, f"Query could not run: {exc}") from exc
    return FileResponse(
        path, media_type="text/csv", filename="bunnycam-visits.csv",
        background=BackgroundTask(path.unlink, missing_ok=True),
        headers={"Cache-Control": "no-store"},
    )


@app.put("/api/captures/{capture_id}/detections")
async def save_detections(capture_id: str, request: Request):
    try:
        payload = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail="Expected JSON detection data")
    detections = payload.get("detections") if isinstance(payload, dict) else None
    if not isinstance(detections, list) or len(detections) > 20:
        raise HTTPException(status_code=422, detail="detections must be a list with at most 20 entries")
    frame_size = payload.get("frame_size")
    if frame_size is not None and (
        not isinstance(frame_size, list) or len(frame_size) != 2 or
        any(type(size) is not int or not 1 <= size <= 10000 for size in frame_size)
    ):
        raise HTTPException(422, "frame_size must contain the image width and height")
    diagnostics = payload.get("diagnostics")
    if diagnostics is not None:
        if not isinstance(diagnostics, dict) or frame_size is None:
            raise HTTPException(422, "Confidence diagnostics require frame_size")
        scores = diagnostics.get("scores")
        floor = diagnostics.get("score_floor")
        threshold = diagnostics.get("sighting_threshold")
        if (
            not isinstance(scores, dict)
            or any(rabbit not in RABBIT_IDS for rabbit in scores)
            or any(type(value) not in (int, float) or not 0 <= value <= 1
                   for value in (floor, threshold, *scores.values()))
            or floor > threshold
        ):
            raise HTTPException(422, "Invalid confidence diagnostics")
        diagnostics = {"scores": scores, "score_floor": floor, "sighting_threshold": threshold}
    overlay_boxes = []
    # The overlay can show multiple boxes per rabbit. Visit tracking uses
    # only the strongest detection for each rabbit in this frame.
    best: dict[str, float] = {}
    for detection in detections:
        if not isinstance(detection, dict):
            raise HTTPException(status_code=422, detail="Each detection must be an object")
        rabbit_id = detection.get("rabbit")
        if not isinstance(rabbit_id, str) or rabbit_id.casefold() not in RABBIT_IDS:
            raise HTTPException(status_code=422, detail="rabbit must be 'aune' or 'dippi'")
        try:
            confidence = float(detection["confidence"])
        except (KeyError, TypeError, ValueError):
            raise HTTPException(status_code=422, detail="Each detection needs a confidence from 0 to 1")
        if not math.isfinite(confidence) or not 0 <= confidence <= 1:
            raise HTTPException(status_code=422, detail="confidence must be from 0 to 1")
        rabbit_id = rabbit_id.casefold()
        best[rabbit_id] = max(confidence, best.get(rabbit_id, 0.0))
        bounds = detection.get("bounds")
        if frame_size is not None:
            if (
                not isinstance(bounds, list) or len(bounds) != 4 or
                any(type(value) not in (int, float) or not 0 <= value <= 1 for value in bounds) or
                bounds[0] >= bounds[2] or bounds[1] >= bounds[3]
            ):
                raise HTTPException(422, "Expected normalized box bounds")
            overlay_boxes.append({"rabbit": rabbit_id, "confidence": confidence, "bounds": bounds})

    return await asyncio.to_thread(write_detections, capture_id, best, frame_size, overlay_boxes, diagnostics)


def write_detections(capture_id, best, frame_size, overlay_boxes, diagnostics):
    with closing(connect_db()) as db:
        db.execute("BEGIN IMMEDIATE")
        capture = db.execute("SELECT received_at FROM captures WHERE id = ?", (capture_id,)).fetchone()
        if capture is None:
            raise HTTPException(404, "Image not found")
        # Replace previous results on retry, including when a new analysis finds
        # no rabbits. Use capture time so inference delays cannot shift visits.
        db.execute("DELETE FROM rabbit_sightings WHERE capture_id = ?", (capture_id,))
        db.executemany(
            "INSERT INTO rabbit_sightings (capture_id, rabbit_id, detected_at, confidence) VALUES (?, ?, ?, ?)",
            [(capture_id, rabbit_id, capture["received_at"], confidence) for rabbit_id, confidence in best.items()],
        )
        if frame_size is not None:
            db.execute(
                "INSERT INTO model_overlays (capture_id, overlay) VALUES (?, ?) "
                "ON CONFLICT(capture_id) DO UPDATE SET overlay = excluded.overlay",
                (capture_id, json.dumps({
                    "width": frame_size[0], "height": frame_size[1], "boxes": overlay_boxes,
                    **(diagnostics or {}),
                })),
            )
        db.commit()
    return {"ok": True, "capture_id": capture_id, "detected": sorted(best)}


@app.post("/upload")
async def upload(request: Request, type: str = "unknown", device: str = "unknown"):
    """Accept raw image/jpeg POSTs from the existing ESP32 camera firmware."""
    content_length = request.headers.get("content-length")
    if content_length and int(content_length) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image exceeds 10 MiB limit")

    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_IMAGE_BYTES:
            raise HTTPException(status_code=413, detail="Image exceeds 10 MiB limit")
        body.extend(chunk)
    if not body:
        raise HTTPException(status_code=400, detail="Empty image")

    return await asyncio.to_thread(store_upload, body, type, device)


def store_upload(body: bytearray, image_type: str, device: str) -> dict:
    try:
        with Image.open(io.BytesIO(body)) as image:
            if image.format != "JPEG":
                raise HTTPException(status_code=415, detail="Expected a JPEG image")
            image.verify()
    except UnidentifiedImageError as exc:
        raise HTTPException(status_code=415, detail="Invalid image") from exc

    capture_id = secrets.token_hex(8)
    filename = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S}_{capture_id}.jpg"
    received_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    image_type = clean_tag(image_type, "unknown")
    device_id = clean_tag(device, "unknown")
    destination = IMAGE_DIR / filename
    # Write the JPEG before making it visible to the detector through SQLite.
    # Remove the file if the database insert fails.
    destination.write_bytes(body)

    try:
        with closing(connect_db()) as db:
            db.execute(
                "INSERT INTO captures (id, filename, device_id, image_type, received_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (capture_id, filename, device_id, image_type, received_at),
            )
            db.commit()
    except Exception:
        destination.unlink(missing_ok=True)
        raise

    return {"ok": True, "id": capture_id}


@app.get("/images/{capture_id}")
def image(capture_id: str):
    return FileResponse(
        image_path_for(capture_id), media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=300"},
    )


@app.get("/assets/favicon.png", include_in_schema=False)
def favicon():
    return FileResponse(BASE_DIR / "static" / "favicon.png", media_type="image/png")


@app.get("/assets/rabbit-illustrations.png")
def rabbit_illustrations():
    # This screenshot contains the original Aune and Dippi drawings used by the chart.
    return FileResponse(BASE_DIR / "static" / "rabbit-illustrations.png", media_type="image/png")


@app.post("/captures/{capture_id}/review")
@app.post("/images/captures/{capture_id}/review")
@app.post("/api/captures/{capture_id}/review")
def review(
    request: Request,
    capture_id: str,
    state: str = Query(pattern="^(keep|discard)$"),
    return_state: str = Query(default="all", pattern="^(all|new|keep|discard)$"),
    device: str = Query(default="", max_length=100),
    page: int = Query(default=1, ge=1),
):
    time_filters = capture_filters(request)
    with closing(connect_db()) as db:
        result = db.execute(
            """UPDATE captures SET review_state = ?, discarded_at =
                CASE WHEN ? = 'discard' THEN COALESCE(discarded_at, ?) ELSE NULL END
                WHERE id = ?""",
            (state, state, datetime.now(timezone.utc).isoformat(timespec="seconds"), capture_id),
        )
        db.commit()
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Image not found")
    if request.url.path.startswith("/api/"):
        return Response(status_code=204)
    return_query = {"state": return_state, **time_filters}
    if device:
        return_query["device"] = device
    if page > 1:
        return_query["page"] = page
    return RedirectResponse(url=f"/annotations?{urlencode(return_query)}", status_code=303)


@app.get("/healthz")
def health():
    return {"ok": True}
