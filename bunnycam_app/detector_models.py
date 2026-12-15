"""Checkpoint selection shared by the web app and the detector worker."""
import json
from pathlib import Path
import re
import sqlite3

MODEL_NAME_PATTERN = re.compile(r"Model ([0-9]+)\.([0-9]+)-([A-Za-z0-9_]+)\.(?:pt|onnx)", re.IGNORECASE)
APPROVED_DIR = Path(__file__).with_name("pilot_weights")


def approved_checkpoint(name: str | None, model_dir: Path | None = None) -> Path | None:
    if not isinstance(name, str) or not MODEL_NAME_PATTERN.fullmatch(name):
        return None
    if name.lower().endswith(".onnx"):
        if model_dir is None:
            return None
        path = model_dir / name
    else:
        path = APPROVED_DIR / name
    # The upload endpoint cannot write into this directory.
    if path.is_file() and not path.is_symlink():
        return path
    return None


def model_assignments(db: sqlite3.Connection) -> tuple[str | None, dict[str, str | None]]:
    default = None
    cameras = {}
    for key, value in db.execute(
        """SELECT setting_key, setting_value FROM app_settings
           WHERE setting_key = 'active_model' OR setting_key GLOB 'camera_model:*'"""
    ):
        model = json.loads(value)
        if key == "active_model":
            default = model
        else:
            cameras[key.removeprefix("camera_model:")] = model
    return default, cameras
