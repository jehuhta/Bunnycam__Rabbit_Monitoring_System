"""Run approved checkpoints against fresh frames on the Pi."""
import json
import logging
import os
import sqlite3
import time
from contextlib import closing
from functools import lru_cache
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen

import torch
from ultralytics import YOLO

from onnx_detector import OnnxDetector
from detector_models import (
    DEFAULT_SIGHTING_CONFIDENCE_PERCENT, MIN_SIGHTING_CONFIDENCE_PERCENT,
    approved_checkpoint, model_assignments,
)

DATA = Path(os.environ["BUNNYCAM_DATA_DIR"])
HEARTBEAT = Path(os.environ.get("XDG_RUNTIME_DIR") or DATA) / "bunnycam-pilot-detector.json"
DIAGNOSTIC_CONFIDENCE = MIN_SIGHTING_CONFIDENCE_PERCENT / 100


def latest_frames():
    cutoff = (datetime.now(timezone.utc) - timedelta(seconds=90)).isoformat()
    with closing(sqlite3.connect(DATA / "bunnycam.sqlite3", timeout=5)) as db:
        default, assignments = model_assignments(db)
        row = db.execute(
            "SELECT setting_value FROM app_settings WHERE setting_key = 'sighting_confidence_percent'"
        ).fetchone()
        threshold_percent = json.loads(row[0]) if row else DEFAULT_SIGHTING_CONFIDENCE_PERCENT
        rows = db.execute(
            """SELECT device_id, id, filename FROM captures WHERE received_at >= ?
               AND review_state != 'discard' ORDER BY received_at DESC, id DESC""",
            (cutoff,),
        )
        # Process only the newest eligible frame per camera. After a slowdown,
        # the worker can resume live detection without replaying a backlog.
        newest = {}
        for device, capture_id, filename in rows:
            checkpoint = approved_checkpoint(assignments.get(device, default), DATA / "models")
            if checkpoint is not None:
                newest.setdefault(device, (capture_id, filename, checkpoint))
        return newest, threshold_percent / 100


@lru_cache(maxsize=2)
def load_model(checkpoint: Path):
    if checkpoint.suffix.lower() == ".onnx":
        return OnnxDetector(checkpoint)
    model = YOLO(str(checkpoint), task="detect")
    if {name.casefold() for name in model.names.values()} != {"aune", "dippi"}:
        raise ValueError(f"Unexpected checkpoint labels: {model.names}")
    return model


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)
    processed = {}
    failures = {}
    while True:
        frames, sighting_threshold = latest_frames()
        # A model switch invalidates the last result even if the image is unchanged.
        for device in tuple(processed):
            frame = frames.get(device)
            if frame is None or processed[device]["model"] != frame[2].name:
                del processed[device]
        for device, (capture_id, filename, checkpoint) in frames.items():
            if processed.get(device, {}).get("capture_id") == capture_id:
                continue
            if time.monotonic() < failures.get(checkpoint, 0):
                continue
            try:
                started = time.monotonic()
                model = load_model(checkpoint)
                image_path = DATA / "images" / filename
                if isinstance(model, OnnxDetector):
                    candidates, (height, width) = model.detect(image_path, DIAGNOSTIC_CONFIDENCE, 20)
                else:
                    result = model.predict(
                        str(image_path), device="cpu", imgsz=640,
                        conf=DIAGNOSTIC_CONFIDENCE, max_det=20, verbose=False,
                    )[0]
                    candidates = [
                        {"rabbit": result.names[int(label)].casefold(), "confidence": confidence, "bounds": bounds}
                        for label, confidence, bounds in zip(
                            result.boxes.cls.tolist(), result.boxes.conf.tolist(), result.boxes.xyxyn.tolist()
                        )
                    ]
                    height, width = result.orig_shape
                # Keep the best score per rabbit down to the diagnostic floor for review.
                # Only boxes above the configured sighting threshold enter visit tracking.
                scores = {}
                for candidate in candidates:
                    rabbit = candidate["rabbit"]
                    scores[rabbit] = max(scores.get(rabbit, 0), candidate["confidence"])
                detections = [
                    candidate for candidate in candidates
                    if candidate["confidence"] >= sighting_threshold
                ]
                diagnostics = {
                    "scores": scores, "score_floor": DIAGNOSTIC_CONFIDENCE,
                    "sighting_threshold": sighting_threshold,
                }
                request = Request(
                    f"http://127.0.0.1:8081/api/captures/{capture_id}/detections",
                    data=json.dumps({
                        "detections": detections, "frame_size": [width, height], "diagnostics": diagnostics,
                    }).encode(),
                    headers={"Content-Type": "application/json"}, method="PUT",
                )
                with urlopen(request, timeout=5):
                    pass
                # Mark the frame complete only after the API accepts the results.
                # A failed request leaves it eligible for another attempt.
                processed[device] = {
                    "capture_id": capture_id, "model": checkpoint.name,
                    "width": width, "height": height, "boxes": detections,
                    **diagnostics,
                }
                logging.info("%s %s %s %.2fs %s", device, checkpoint.name, capture_id, time.monotonic() - started, detections)
            except Exception:
                failures[checkpoint] = time.monotonic() + 10
                logging.exception("Could not analyze %s on %s with %s", capture_id, device, checkpoint.name)
        # Replace the heartbeat atomically so the dashboard always reads complete JSON.
        temp = HEARTBEAT.with_suffix(".tmp")
        temp.write_text(json.dumps({"active": bool(processed), "updated": time.time(), "frames": processed}))
        temp.replace(HEARTBEAT)
        time.sleep(5)


if __name__ == "__main__":
    main()
