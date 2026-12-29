from contextlib import closing

import pytest
from playwright.sync_api import expect, sync_playwright


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as playwright:
        browser = playwright.firefox.launch()
        yield browser
        browser.close()


@pytest.fixture
def editor(web, server, browser, jpeg):
    frames = [web.store_upload(jpeg, "sample", "bunnycam-cam-1")["id"] for _ in range(4)]
    with closing(web.connect_db()) as db, db:
        for index, frame in enumerate(frames):
            db.execute("UPDATE captures SET received_at = ? WHERE id = ?",
                       (f"2026-01-01T00:00:0{4-index}+00:00", frame))
    threshold = web.get_settings()["sighting_confidence_percent"] / 100
    for frame, score in zip(frames[1:3], (threshold, 0.97)):
        web.write_detections(
            frame, {"aune": score}, [640, 480],
            [{"rabbit": "aune", "confidence": score, "bounds": [0.1, 0.1, 0.4, 0.4]}],
            {"scores": {"aune": score}, "sighting_threshold": threshold, "score_floor": 0.01},
        )
    page = browser.new_page()
    page.goto(f"{server}/annotate/{frames[0]}?state=all")
    page.wait_for_function("document.querySelector('#overlay').width === 640")
    yield page, frames
    page.close()


def draw_box(page):
    canvas = page.locator("#overlay")
    canvas.scroll_into_view_if_needed()
    rect = canvas.bounding_box()
    page.mouse.move(rect["x"] + 30, rect["y"] + 30)
    page.mouse.down()
    page.mouse.move(rect["x"] + 130, rect["y"] + 130)
    page.mouse.up()


def test_next_does_not_save(web, editor):
    """Next leaves plain, high-confidence and edited frames unsaved and restores drafts."""
    page, frames = editor
    writes = []
    page.on("request", lambda request: writes.append(request.url) if request.method in ("PUT", "POST") else None)
    for index in range(3):
        if index == 2:
            draw_box(page)
        page.locator("#next").click()
        page.wait_for_url(f"**/annotate/{frames[index + 1]}?state=all")
    page.locator("#previous").click()
    expect(page.locator("#message")).to_have_text("Unsaved labels restored.")
    assert writes == []
    for frame in frames[:3]:
        assert web.capture_row(frame)["review_state"] == "new"
        assert not web.annotation_data(frame)["annotated"]


def test_keyboard_shortcuts(web, editor):
    """Firefox hotkeys switch rabbits, reset boxes, navigate, save and discard."""
    page, frames = editor
    page.locator("#show-model-boxes").click()
    for key, rabbit in [("2", "1"), ("1", "0"), ("2", "1")]:
        page.keyboard.press(key)
        expect(page.locator("button.selected")).to_have_attribute("data-class", rabbit)
    draw_box(page)
    page.keyboard.press("r")
    expect(page.locator("#message")).to_have_text("All boxes reset.")
    page.keyboard.press("ArrowRight")
    page.wait_for_url(f"**/annotate/{frames[1]}?state=all")
    page.keyboard.press("ArrowLeft")
    page.wait_for_url(f"**/annotate/{frames[0]}?state=all")
    assert not web.annotation_data(frames[0])["annotated"]
    draw_box(page)
    page.keyboard.press("Space")
    page.wait_for_url(f"**/annotate/{frames[1]}?state=all")
    expect(page.locator("#write-status")).to_have_text("All changes saved.")
    boxes = web.annotation_data(frames[0])["boxes"]
    assert [box["class_id"] for box in boxes] == [1]
    page.keyboard.press("e")
    page.wait_for_url(f"**/annotate/{frames[2]}?state=all")
    expect(page.locator("#write-status")).to_have_text("All changes saved.")
    assert web.capture_row(frames[1])["review_state"] == "discard"


def test_touch_editor_avoids_text_focus(server, browser, editor):
    """Touch navigation and drawing leave the hidden shortcut input unfocused."""
    _, frames = editor
    page = browser.new_page(has_touch=True, viewport={"width": 390, "height": 844})
    try:
        page.goto(f"{server}/annotate/{frames[0]}?state=all")
        page.wait_for_function("document.querySelector('#overlay').width === 640")
        assert not page.evaluate("matchMedia('(hover: hover) and (pointer: fine)').matches")
        expect(page.locator("#keyboard-capture")).not_to_be_focused()
        page.locator("#show-model-boxes").tap()
        expect(page.locator("#keyboard-capture")).not_to_be_focused()
        page.locator("#overlay").tap()
        expect(page.locator("#keyboard-capture")).not_to_be_focused()
        page.locator("#next").tap()
        page.wait_for_url(f"**/annotate/{frames[1]}?state=all")
        expect(page.locator("#keyboard-capture")).not_to_be_focused()
    finally:
        page.close()
