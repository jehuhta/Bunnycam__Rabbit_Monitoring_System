import io
import json
from contextlib import closing
from datetime import datetime, timedelta, timezone

import httpx
import pytest


@pytest.fixture
def messages(web, monkeypatch):
    sent = []

    def accept(request, timeout):
        sent.append(request)
        receipt = {"event": "message", "topic": request.full_url.rsplit("/", 1)[-1], "id": "test"}
        return io.BytesIO(json.dumps(receipt).encode())

    monkeypatch.setattr(web, "urlopen", accept)
    yield sent
    with closing(web.connect_db()) as db, db:
        db.execute("DELETE FROM app_settings WHERE setting_key GLOB 'notified_alert:camera:*'")
        db.execute("DELETE FROM notification_limits WHERE scope = 'test'")


def test_camera_transitions(web, jpeg, messages):
    """Each camera alerts once per outage and once after a fresh upload."""
    from ntfy_replies import check_alerts

    check_alerts()
    assert not messages
    devices = ["bunnycam-cam-1", "bunnycam-cam-2"]
    for device in devices:
        web.store_upload(jpeg, "sample", device)
    check_alerts()
    assert not messages
    old = datetime.now(timezone.utc) - timedelta(minutes=web.get_settings()["camera_stale_minutes"] + 1)
    with closing(web.connect_db()) as db, db:
        db.execute("UPDATE captures SET received_at = ?", (old.isoformat(),))
    check_alerts()
    check_alerts()
    assert len(messages) == 2
    assert all(b"offline" in msg.data for msg in messages)
    web.store_upload(jpeg, "sample", devices[1])
    check_alerts()
    check_alerts()
    assert len(messages) == 3
    assert b"Box 2 camera is back online" in messages[-1].data
    web.store_upload(jpeg, "sample", devices[0])
    check_alerts()
    assert len(messages) == 4
    assert b"Box 1 camera is back online" in messages[-1].data


def test_camera_retry_and_disabled_alerts(web, jpeg, messages, monkeypatch):
    """Disabled alerts stay quiet and failed deliveries retry on the next poll."""
    import ntfy_replies

    settings = web.get_settings()
    monkeypatch.setattr(ntfy_replies, "get_settings", lambda: settings)
    web.store_upload(jpeg, "sample", "bunnycam-cam-1")
    with closing(web.connect_db()) as db, db:
        db.execute("UPDATE captures SET received_at = '2020-01-01T00:00:00+00:00'")
    settings["phone_alerts_enabled"] = False
    ntfy_replies.check_alerts()
    assert not messages
    settings["phone_alerts_enabled"] = True

    def unavailable(*args, **kwargs):
        raise OSError("ntfy unavailable")

    with monkeypatch.context() as failed:
        failed.setattr(web, "urlopen", unavailable)
        ntfy_replies.check_alerts()
    ntfy_replies.check_alerts()
    assert len(messages) == 1
    assert b"offline" in messages[0].data


@pytest.mark.parametrize("kind, phrase, priority", [
    ("camera_offline", "is offline", "alert_priority"),
    ("camera_online", "is back online", "return_priority"),
], ids=["offline", "back online"])
def test_settings_camera_notification(web, server, messages, kind, phrase, priority):
    """Settings sends a labelled camera test at the saved priority."""
    with httpx.Client(base_url=server, trust_env=False) as client:
        assert f'data-test-alert="{kind}"' in client.get("/settings").text
        response = client.post("/api/notifications/test", json={
            "kind": kind, "rabbit": "aune", "device": "bunnycam-cam-2",
        })
    assert response.status_code == 200
    request, = messages
    assert request.data.decode().startswith(f"TEST: Box 2 camera {phrase}")
    assert request.get_header("Priority") == str(web.get_settings()[priority])
    with closing(web.connect_db()) as db:
        assert not db.execute("SELECT 1 FROM app_settings WHERE setting_key GLOB 'notified_alert:camera:*'").fetchone()
