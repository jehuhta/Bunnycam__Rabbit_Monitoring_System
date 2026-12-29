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
    frame(0, score=0.99)
    for seconds in (0, 30, 60, 90, 120):
        if seconds:
            frame(seconds, rabbit=None)
        assert web.sighting_visits()["visits"] == []
        assert list(web.iter_sighting_visits(active_only=True)) == []
        assert last_seen(web)["aune"] is None

    result = web.visit_sql(web.VisitSqlInput(sql="SELECT COUNT(*) FROM visits"))
    assert result["rows"] == [[0]]


@pytest.mark.parametrize("gap", [30, 60, 90])
def test_two_of_three_confirm_visit_and_timer(web, frame, gap):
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
])
def test_detections_must_match(web, frame, other):
    frame(0)
    frame(30, **other)
    assert web.sighting_visits()["visits"] == []
    assert all(value is None for value in last_seen(web).values())


def test_fourth_frame_and_expired_candidate_do_not_count(web, frame):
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
