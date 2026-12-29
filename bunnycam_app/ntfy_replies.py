"""Reply to exact rabbit names on the configured Bunnycam topic."""
import json
import logging
import re
import time
from contextlib import closing
from datetime import datetime, timezone
from threading import Thread
from urllib.request import urlopen

from app import (
    RABBIT_IDS, connect_db, get_settings, notification_retry_after, notify_missed_visit, rabbit_status,
    rabbit_visit_summary, send_notification,
)


def handle_event(event, settings):
    if event.get("event") != "message" or event.get("topic") != settings["ntfy_topic"]:
        return
    name = event.get("message", "").strip().casefold()
    if name in RABBIT_IDS and not notification_retry_after("reply"):
        send_notification(get_settings(), rabbit_visit_summary(name), test=False, reply=True)


def check_alerts():
    settings = get_settings()
    with closing(connect_db()) as db:
        if not settings["phone_alerts_enabled"]:
            db.execute("DELETE FROM app_settings WHERE setting_key GLOB 'notified_alert:*'")
            db.commit()
            return
        for rabbit in rabbit_status(settings):
            key = "notified_alert:" + rabbit["rabbit_id"]
            row = db.execute("SELECT setting_value FROM app_settings WHERE setting_key = ?", (key,)).fetchone()
            if row is None:
                if rabbit["state"] == "alert":
                    notify_missed_visit(settings, rabbit)
                    db.execute("INSERT INTO app_settings VALUES (?, ?)", (key, json.dumps(rabbit["last_seen_at"])))
                    db.commit()
                continue
            if rabbit["state"] != "normal" or not rabbit["last_seen_at"]:
                continue
            last_seen = datetime.fromisoformat(rabbit["last_seen_at"]).replace(tzinfo=timezone.utc)
            previous = datetime.fromisoformat(json.loads(row[0])).replace(tzinfo=timezone.utc)
            if last_seen <= previous:
                continue
            send_notification(
                settings, f"{rabbit['label']} is back at {rabbit['location']}!",
                test=False, recovered=True,
            )
            db.execute("DELETE FROM app_settings WHERE setting_key = ?", (key,))
            db.commit()


def monitor_alerts():
    while True:
        try:
            check_alerts()
        except Exception as exc:
            logging.warning("Alert check failed (%s)", type(exc).__name__)
        time.sleep(10)


def listen():
    settings = get_settings()
    topic = settings["ntfy_topic"]
    if not re.fullmatch(r"bunnycam-[0-9a-f]{32}", topic):
        raise ValueError("Invalid ntfy topic")
    # Subscribe to new events only. Never replay requests from before startup.
    with urlopen(f"https://ntfy.sh/{topic}/json", timeout=90) as stream:
        logging.info("Connected to ntfy")
        for line in stream:
            try:
                handle_event(json.loads(line), settings)
            except Exception as exc:
                logging.warning("Could not process event (%s)", type(exc).__name__)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    Thread(target=monitor_alerts, daemon=True).start()
    while True:
        try:
            listen()
        except Exception as exc:
            logging.warning("Reconnecting to ntfy (%s)", type(exc).__name__)
        time.sleep(5)
