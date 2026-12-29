import io
import threading
import time
from contextlib import closing

import pytest
import uvicorn
from PIL import Image


@pytest.fixture(scope="session")
def web(tmp_path_factory):
    # Importing app creates the database, so isolate it before the first import.
    with pytest.MonkeyPatch.context() as env:
        data_dir = tmp_path_factory.mktemp("bunnycam")
        env.setenv("BUNNYCAM_DATA_DIR", str(data_dir))
        # The detector heartbeat normally lives in the user's runtime directory.
        env.setenv("XDG_RUNTIME_DIR", str(data_dir))
        import app

        if app.DATA_DIR != data_dir:
            pytest.fail("Bunnycam was already imported with a different data directory")
        if app.PILOT_HEARTBEAT.parent != data_dir:
            pytest.fail("Bunnycam is using a heartbeat outside the test directory")
        yield app


@pytest.fixture(autouse=True)
def empty_captures(web):
    with closing(web.connect_db()) as db, db:
        db.execute("DELETE FROM captures")
    for image in web.IMAGE_DIR.iterdir():
        image.unlink()


@pytest.fixture
def jpeg():
    image = io.BytesIO()
    Image.new("RGB", (640, 480)).save(image, "JPEG")
    return image.getvalue()


@pytest.fixture(scope="session")
def server(web):
    config = uvicorn.Config(web.app, host="127.0.0.1", port=0, log_level="warning")
    service = uvicorn.Server(config)
    thread = threading.Thread(target=service.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not service.started:
            if not thread.is_alive() or time.monotonic() > deadline:
                pytest.fail("Bunnycam test server did not start")
            time.sleep(0.01)
        port = service.servers[0].sockets[0].getsockname()[1]
        yield f"http://127.0.0.1:{port}"
    finally:
        service.should_exit = True
        thread.join(timeout=10)
