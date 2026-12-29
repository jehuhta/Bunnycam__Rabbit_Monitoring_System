import asyncio

import httpx
import pytest


LIMIT = 10 * 1024 * 1024


def post_upload(web, body, headers=None):
    async def send():
        transport = httpx.ASGITransport(app=web.app, client=("192.168.1.20", 1234))
        async with httpx.AsyncClient(transport=transport, base_url="http://192.168.1.15:8081") as client:
            return await client.post("/upload?device=bunnycam-cam-1&type=sample", content=body, headers=headers)

    return asyncio.run(send())


def test_oversized_content_length_rejected_before_reading(web):
    """Reject a declared size over 10 MiB before reading the body."""
    async def body():
        pytest.fail("The server read the body despite the oversized Content-Length")
        yield b""

    response = post_upload(web, body(), {"Content-Length": str(LIMIT + 1)})
    assert response.status_code == 413
    assert not list(web.IMAGE_DIR.iterdir())


def test_oversized_stream_stops_at_first_excess_byte(web):
    """Stop reading a stream at the first byte over 10 MiB."""
    async def body():
        for _ in range(160):
            yield b"x" * 65536
        yield b"x"
        pytest.fail("The server kept reading after the upload exceeded 10 MiB")

    response = post_upload(web, body())
    assert "content-length" not in response.request.headers
    assert response.status_code == 413
    assert not list(web.IMAGE_DIR.iterdir())


@pytest.mark.parametrize("streamed", [False, True], ids=["declared size", "streamed"])
def test_exactly_10_mib_is_accepted(web, jpeg, streamed):
    """Accept a JPEG of exactly 10 MiB"""
    # JPEG readers accept padding after the end marker.
    image = jpeg.ljust(LIMIT, b"\0")

    async def chunks():
        for start in range(0, LIMIT, 65536):
            yield image[start:start + 65536]

    response = post_upload(web, chunks() if streamed else image)
    assert response.status_code == 200
    assert web.image_path_for(response.json()["id"]).stat().st_size == LIMIT
