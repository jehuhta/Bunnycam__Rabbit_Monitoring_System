"""Checkpoint selection shared by the web app and the detector worker."""
import json
from pathlib import Path
import sqlite3

DEFAULT_SIGHTING_CONFIDENCE_PERCENT = 35
MIN_SIGHTING_CONFIDENCE_PERCENT = 5

APPROVED_DIR = Path(__file__).with_name("pilot_weights")


def valid_model_filename(name: object) -> bool:
    return (
        isinstance(name, str)
        and bool(Path(name).stem.strip(". "))
        and not any(char in name for char in ("/", "\\"))
        and all(char.isprintable() for char in name)
        and Path(name).suffix.lower() in {".pt", ".onnx"}
        and len(name.encode("utf-8")) <= 255
    )


def approved_checkpoint(name: str | None, model_dir: Path | None = None) -> Path | None:
    if not valid_model_filename(name):
        return None
    # Validated ONNX files run from the upload directory. A PyTorch checkpoint
    # must be installed separately in the Pi’s approval directory.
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
    # A missing camera entry inherits the default. An explicit null pauses
    # detection on that camera even when a default model is active.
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
