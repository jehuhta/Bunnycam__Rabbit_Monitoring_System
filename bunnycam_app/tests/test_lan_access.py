import asyncio

import httpx


def lan_client(web):
    transport = httpx.ASGITransport(app=web.app, client=("192.168.1.20", 1234))
    return httpx.AsyncClient(transport=transport, base_url="http://192.168.1.15:8081")


def test_lan_blocks_all_routes_except_camera_upload(web):
    """Every dashboard, API, image and documentation route denies LAN access."""
    async def check():
        async with lan_client(web) as client:
            for route in web.app.routes:
                path = route.path.replace("{capture_id}", "sample").replace("{visit_id}", "sample")
                for method in sorted(route.methods):
                    if (method, path) == ("POST", "/upload"):
                        continue
                    response = await client.request(method, path)
                    assert response.status_code == 403, f"{method} {path} returned {response.status_code}"
                    assert response.content == b"", f"{method} {path} leaked a response body"

    asyncio.run(check())


def test_lan_cannot_claim_loopback_access(web):
    """A local Host or forwarded address cannot unlock the dashboard over Wi-Fi."""
    async def check():
        async with lan_client(web) as client:
            response = await client.get("/", headers={
                "Host": "127.0.0.1:8081",
                "X-Forwarded-For": "127.0.0.1",
                "X-Forwarded-Host": "127.0.0.1:8081",
            })
            assert response.status_code == 403
            assert response.content == b""

    asyncio.run(check())


def test_lan_allows_camera_upload_only(web, jpeg):
    """Only POST /upload accepts a camera JPEG over Wi-Fi."""
    async def check():
        async with lan_client(web) as client:
            for method, path in [("GET", "/upload"), ("PUT", "/upload"), ("POST", "/upload/")]:
                response = await client.request(method, path)
                assert response.status_code == 403
            response = await client.post(
                "/upload?device=bunnycam-cam-1&type=sample",
                content=jpeg, headers={"Content-Type": "image/jpeg"},
            )
            assert response.status_code == 200
            capture_id = response.json()["id"]
            assert web.image_path_for(capture_id).read_bytes() == jpeg
            assert (await client.get(f"/images/{capture_id}")).status_code == 403

    asyncio.run(check())


def test_loopback_still_serves_dashboard_and_status(server):
    """The local tunnel and detector can still reach the dashboard and status API."""
    with httpx.Client(base_url=server, trust_env=False) as client:
        dashboard = client.get("/")
        assert dashboard.status_code == 200
        assert "Bunnycam" in dashboard.text
        status = client.get("/api/status")
        assert status.status_code == 200
        assert "cameras" in status.json()
