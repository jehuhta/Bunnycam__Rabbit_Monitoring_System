"""Run the trusted prototype checkpoint against fresh frames on the Pi."""
import json
import logging
import os
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen

import torch
from ultralytics import YOLO

DATA = Path(os.environ["BUNNYCAM_DATA_DIR"])
CHECKPOINT = Path(__file__).with_name("pilot_weights") / "Model 0.01-Prototype_Train15.pt"
HEARTBEAT = Path(os.environ.get("XDG_RUNTIME_DIR") or DATA) / "bunnycam-pilot-detector.json"
SIGHTING_CONFIDENCE = 0.35
DIAGNOSTIC_CONFIDENCE = 0.05


def latest_frames():
    cutoff = (datetime.now(timezone.utc) - timedelta(seconds=90)).isoformat()
    with closing(sqlite3.connect(DATA / "bunnycam.sqlite3", timeout=5)) as db:
        selected = db.execute(
            "SELECT setting_value FROM app_settings WHERE setting_key = 'active_model'"
        ).fetchone()
        if not selected or json.loads(selected[0]) != CHECKPOINT.name:
            return False, []
        rows = db.execute(
            """SELECT device_id, id, filename FROM captures WHERE received_at >= ?
               AND review_state != 'discard' ORDER BY received_at DESC, id DESC""",
            (cutoff,),
        )
        newest = {}
        for device, capture_id, filename in rows:
            newest.setdefault(device, (capture_id, filename))
        return True, newest.items()


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)
    model = YOLO(str(CHECKPOINT), task="detect")
    if {name.casefold() for name in model.names.values()} != {"aune", "dippi"}:
        raise ValueError(f"Unexpected checkpoint labels: {model.names}")
    processed = {}
    while True:
        active, frames = latest_frames()
        for device, (capture_id, filename) in frames:
            if processed.get(device, {}).get("capture_id") == capture_id:
                continue
            try:
                started = time.monotonic()
                result = model.predict(
                    str(DATA / "images" / filename), device="cpu", imgsz=640,
                    conf=DIAGNOSTIC_CONFIDENCE, max_det=20, verbose=False,
                )[0]
                candidates = [
                    {"rabbit": result.names[int(label)].casefold(), "confidence": confidence, "bounds": bounds}
                    for label, confidence, bounds in zip(
                        result.boxes.cls.tolist(), result.boxes.conf.tolist(), result.boxes.xyxyn.tolist()
                    )
                ]
                scores = {}
                for candidate in candidates:
                    rabbit = candidate["rabbit"]
                    scores[rabbit] = max(scores.get(rabbit, 0), candidate["confidence"])
                detections = [
                    candidate for candidate in candidates
                    if candidate["confidence"] >= SIGHTING_CONFIDENCE
                ]
                height, width = result.orig_shape
                diagnostics = {
                    "scores": scores, "score_floor": DIAGNOSTIC_CONFIDENCE,
                    "sighting_threshold": SIGHTING_CONFIDENCE,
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
                processed[device] = {
                    "capture_id": capture_id, "width": width, "height": height, "boxes": detections,
                    **diagnostics,
                }
                logging.info("%s %s %.2fs %s", device, capture_id, time.monotonic() - started, detections)
            except Exception:
                logging.exception("Could not analyze %s on %s", capture_id, device)
        temp = HEARTBEAT.with_suffix(".tmp")
        temp.write_text(json.dumps({"active": active, "updated": time.time(), "frames": processed if active else {}}))
        temp.replace(HEARTBEAT)
        time.sleep(5)


if __name__ == "__main__":
    main()
