from __future__ import annotations

import os
import re
import secrets
import sqlite3
import io
import json
import shutil
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from PIL import Image, UnidentifiedImageError


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("BUNNYCAM_DATA_DIR", BASE_DIR / "data")).expanduser()
IMAGE_DIR = DATA_DIR / "images"
DB_PATH = DATA_DIR / "bunnycam.sqlite3"
MAX_IMAGE_BYTES = 10 * 1024 * 1024
ID_PATTERN = re.compile(r"[^A-Za-z0-9_-]")
DEFAULT_CAMERAS = {
    "bunnycam-cam-1": "Box 1",
    "bunnycam-cam-2": "Box 2",
}
DEFAULT_SETTINGS = {
    "camera_stale_minutes": 3,
    "low_storage_percent": 15,
}
DEFAULT_CAMERA_PROFILE = {
    "quiet_enabled": False,
    "quiet_start": "22:00",
    "quiet_end": "06:00",
    "brief_visit_seconds": 300,
    "extended_visit_seconds": 1200,
    "overstay_enabled": False,
    "overstay_visit_seconds": 1800,
}

DATA_DIR.mkdir(parents=True, exist_ok=True)
IMAGE_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="Bunnycam Dataset Builder")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


def connect_db() -> sqlite3.Connection:
    db = sqlite3.connect(DB_PATH, timeout=10)
    db.row_factory = sqlite3.Row
    return db


def init_db() -> None:
    with closing(connect_db()) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute(
            """CREATE TABLE IF NOT EXISTS captures (
                id TEXT PRIMARY KEY,
                filename TEXT NOT NULL UNIQUE,
                device_id TEXT NOT NULL,
                image_type TEXT NOT NULL,
                received_at TEXT NOT NULL,
                review_state TEXT NOT NULL DEFAULT 'new'
                    CHECK (review_state IN ('new', 'keep', 'discard'))
            )"""
        )
        db.execute(
            """CREATE TABLE IF NOT EXISTS app_settings (
                setting_key TEXT PRIMARY KEY,
                setting_value TEXT NOT NULL
            )"""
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
            if not key.startswith(("camera_label:", "camera_profile:"))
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
    return {**settings, "camera_labels": labels, "camera_profiles": profiles}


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
               FROM captures AS c
               WHERE received_at = (SELECT MAX(received_at) FROM captures WHERE device_id = c.device_id)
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


@app.get("/", response_class=HTMLResponse)
@app.get("/images", response_class=HTMLResponse)
@app.get("/images/", response_class=HTMLResponse)
def gallery(
    request: Request,
    state: str = Query(default="all", pattern="^(all|new|keep|discard)$"),
):
    sql = "SELECT * FROM captures"
    params: tuple[str, ...] = ()
    if state != "all":
        sql += " WHERE review_state = ?"
        params = (state,)
    sql += " ORDER BY received_at DESC LIMIT 200"

    with closing(connect_db()) as db:
        captures = db.execute(sql, params).fetchall()
        counts = {
            row["review_state"]: row["count"]
            for row in db.execute(
                "SELECT review_state, COUNT(*) AS count FROM captures GROUP BY review_state"
            ).fetchall()
        }

    settings = get_settings()
    cameras = camera_status(settings)
    storage = storage_status(settings["low_storage_percent"])

    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "captures": captures,
            "state": state,
            "counts": {key: counts.get(key, 0) for key in ("new", "keep", "discard")},
            "settings": settings,
            "cameras": cameras,
            "storage": storage,
            "format_age": format_age,
            "format_bytes": format_bytes,
        },
    )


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
        "low_storage_percent": (1, 50),
    }
    for key, (low, high) in bounds.items():
        if key in payload:
            value = payload[key]
            if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                raise HTTPException(status_code=422, detail=f"{key} must be between {low} and {high}")
            updated[key] = value

    current = get_settings()
    profiles = payload.get("camera_profiles", {})
    if not isinstance(profiles, dict):
        raise HTTPException(status_code=422, detail="camera_profiles must be an object")
    for device_id, profile in profiles.items():
        if device_id not in current["camera_profiles"] or not isinstance(profile, dict):
            raise HTTPException(status_code=422, detail="Settings must belong to a known camera")
        clean_profile = {}
        for key in ("quiet_enabled",):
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

    with closing(connect_db()) as db:
        db.executemany(
            "INSERT INTO app_settings (setting_key, setting_value) VALUES (?, ?) "
            "ON CONFLICT(setting_key) DO UPDATE SET setting_value=excluded.setting_value",
            [(key, json.dumps(value)) for key, value in updated.items()],
        )
        db.commit()
    return {"ok": True, "settings": get_settings()}


@app.get("/api/status")
def status():
    settings = get_settings()
    return {
        "cameras": camera_status(settings),
        "storage": storage_status(settings["low_storage_percent"]),
        "rabbit_detection": "not_configured",
    }


@app.post("/upload")
async def upload(request: Request, type: str = "unknown", device: str = "unknown"):
    """Accept raw image/jpeg POSTs from the existing ESP32 camera firmware."""
    body = await request.body()
    if not body:
        raise HTTPException(status_code=400, detail="Empty image")
    if len(body) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image exceeds 10 MiB limit")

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
    image_type = clean_tag(type, "unknown")
    device_id = clean_tag(device, "unknown")
    destination = IMAGE_DIR / filename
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
    return FileResponse(image_path_for(capture_id), media_type="image/jpeg")


@app.post("/captures/{capture_id}/review")
@app.post("/images/captures/{capture_id}/review")
def review(capture_id: str, state: str = Query(pattern="^(keep|discard)$")):
    with closing(connect_db()) as db:
        result = db.execute(
            "UPDATE captures SET review_state = ? WHERE id = ?", (state, capture_id)
        )
        db.commit()
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Image not found")
    return RedirectResponse(url="/", status_code=303)


@app.get("/healthz")
def health():
    return {"ok": True}
