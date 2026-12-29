from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest


@pytest.fixture
def frame(web):
    start = datetime.now(timezone.utc) - timedelta(minutes=10)

    def capture(seconds, rabbit="aune", box="box-1", score=0.9):
        key = f"{box}-{seconds}"
        timestamp = (start + timedelta(seconds=seconds)).isoformat()
        with closing(web.connect_db()) as db, db:
            db.execute(
                "INSERT INTO captures(id, filename, device_id, image_type, received_at) VALUES (?, ?, ?, ?, ?)",
                (key, key + ".jpg", box, "sample", timestamp),
            )
        scores = {rabbit: score} if rabbit else {}
        web.write_detections(key, scores if score >= 0.35 else {}, [640, 480], [],
                             {"scores": scores, "score_floor": 0.01, "sighting_threshold": 0.35})
        return key

    return capture


def last_seen(web):
    return {r["rabbit_id"]: r["capture_id"] for r in web.rabbit_status(web.get_settings())}


def test_single_detection_never_counts_as_a_visit(web, frame):
    """One detection never creates a visit or starts the alert timer."""
    frame(0, score=0.99)
    for seconds in (0, 30, 60, 90, 120):
        if seconds:
            frame(seconds, rabbit=None)
        assert web.sighting_visits()["visits"] == []
        assert list(web.iter_sighting_visits(active_only=True)) == []
        assert last_seen(web)["aune"] is None

    result = web.visit_sql(web.VisitSqlInput(sql="SELECT COUNT(*) FROM visits"))
    assert result["rows"] == [[0]]


@pytest.mark.parametrize("gap", [30, 60, 90], ids=["30 seconds", "60 seconds", "90 seconds"])
def test_two_of_three_confirm_visit_and_timer(web, frame, gap):
    """Two detections confirm a visit and update the timer"""
    first = frame(0)
    assert web.sighting_visits()["visits"] == []
    assert last_seen(web)["aune"] is None
    if gap > 30:
        frame(30, score=0.2)
    second = frame(gap)
    visit, = web.sighting_visits()["visits"]
    assert visit["start_capture_id"] == first
    assert visit["frames"] == 2
    assert visit["duration_seconds"] == gap
    assert last_seen(web)["aune"] == second


@pytest.mark.parametrize("other", [
    {"box": "box-2"}, {"rabbit": "dippi"}, {"score": 0.2},
], ids=["different camera", "different rabbit", "below threshold"])
def test_detections_must_match(web, frame, other):
    """Reject a mismatched detection"""
    frame(0)
    frame(30, **other)
    assert web.sighting_visits()["visits"] == []
    assert all(value is None for value in last_seen(web).values())


def test_fourth_frame_and_expired_candidate_do_not_count(web, frame):
    """Ignore detections outside the three-frame or 90-second window."""
    frame(0)
    frame(30, None)
    frame(60, None)
    frame(90)
    frame(181)
    assert web.sighting_visits()["visits"] == []
    assert last_seen(web)["aune"] is None
    frame(211)
    visit, = web.sighting_visits()["visits"]
    assert visit["duration_seconds"] == 30


def test_decay_and_isolated_detection_after_visit(web, frame):
    """Decay closes a visit and one later detection cannot restart it."""
    frame(0)
    frame(30)
    frame(60, None)
    last = frame(90)
    frame(120, None)
    frame(150, None)
    assert len(list(web.iter_sighting_visits(active_only=True))) == 1
    frame(180, None)
    assert list(web.iter_sighting_visits(active_only=True)) == []
    frame(210)
    visit, = web.sighting_visits()["visits"]
    assert visit["frames"] == 3
    assert last_seen(web)["aune"] == last


def test_deleting_latest_visit_restores_previous_sighting(web, frame, server):
    """Deleting a false visit removes it from the chart, SQL and alert timer."""
    frame(0)
    previous = frame(30)
    for seconds in (60, 90, 120):
        frame(seconds, None)
    frame(150)
    newest = frame(180)
    assert last_seen(web)["aune"] == newest
    _, false_visit = web.sighting_visits()["visits"]
    try:
        web.delete_visit(false_visit["visit_id"])
        frame(210)
        visit, = web.sighting_visits()["visits"]
        assert visit["start_capture_id"] == "box-1-0"
        result = web.visit_sql(web.VisitSqlInput(sql="SELECT visit_id FROM visits"))
        assert result["rows"] == [[visit["visit_id"]]]
        assert last_seen(web)["aune"] == previous
        assert web.capture_row(newest)["id"] == newest
        frame(240, None)
        frame(270, None)
        frame(300, None)
        frame(330)
        assert last_seen(web)["aune"] == previous
        next_visit = frame(360)
        assert last_seen(web)["aune"] == next_visit
    finally:
        with closing(web.connect_db()) as db, db:
            db.execute("DELETE FROM visit_records WHERE visit_id = ?", (false_visit["visit_id"],))


def test_weak_scores_cannot_confirm_a_lone_detection(web, frame):
    """A lone detection after weak scores cannot extend a visit or reset its timer."""
    frame(0)
    last = frame(30)
    for seconds in (60, 90, 120):
        frame(seconds, score=0.2)
    frame(150)
    visit, = web.sighting_visits()["visits"]
    assert (visit["frames"], visit["duration_seconds"]) == (2, 30)
    assert last_seen(web)["aune"] == last
    confirmed = frame(180)
    visit, = web.sighting_visits()["visits"]
    assert (visit["frames"], visit["duration_seconds"]) == (4, 180)
    assert last_seen(web)["aune"] == confirmed
