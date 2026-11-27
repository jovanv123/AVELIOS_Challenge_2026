from fastapi.testclient import TestClient

from vip.backend.app.main import app

client = TestClient(app)
LOCAL_ORIGIN = "http://localhost:8000"


def test_health_check() -> None:
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_session_rejects_untrusted_origin(monkeypatch) -> None:
    monkeypatch.delenv("APP_ALLOWED_ORIGINS", raising=False)
    response = client.post(
        "/api/session",
        content="v=0\r\n",
        headers={"content-type": "application/sdp"},
    )

    assert response.status_code == 403


def test_session_uses_configured_hosted_origin(monkeypatch) -> None:
    monkeypatch.setenv("APP_ALLOWED_ORIGINS", "https://game.example")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    response = client.post(
        "/api/session",
        content="v=0\r\n",
        headers={
            "content-type": "application/sdp",
            "origin": "https://game.example",
        },
    )

    assert response.status_code == 503
    assert "OPENAI_API_KEY" in response.json()["detail"]


def test_session_rejects_empty_offer() -> None:
    response = client.post(
        "/api/session",
        content=" ",
        headers={
            "content-type": "application/sdp",
            "origin": LOCAL_ORIGIN,
        },
    )

    assert response.status_code == 400


def test_session_requires_server_api_key(monkeypatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    response = client.post(
        "/api/session",
        content="v=0\r\n",
        headers={
            "content-type": "application/sdp",
            "origin": LOCAL_ORIGIN,
        },
    )

    assert response.status_code == 503
    assert "OPENAI_API_KEY" in response.json()["detail"]


def test_session_forwards_offer_and_returns_sdp(monkeypatch) -> None:
    captured = {}

    class FakeResponse:
        is_success = True
        status_code = 201
        headers = {"Location": "/v1/realtime/calls/rt_test"}
        text = "v=0\r\nanswer"

    class FakeAsyncClient:
        def __init__(self, timeout: float) -> None:
            assert timeout == 20.0

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args) -> None:
            return None

        async def post(self, url: str, *, headers: dict, files: dict):
            captured.update(url=url, headers=headers, files=files)
            return FakeResponse()

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr("vip.backend.app.main.httpx.AsyncClient", FakeAsyncClient)
    response = client.post(
        "/api/session",
        content="v=0\r\n",
        headers={
            "content-type": "application/sdp",
            "origin": LOCAL_ORIGIN,
        },
    )

    assert response.status_code == 201
    assert response.headers["content-type"] == "application/sdp"
    assert response.headers["x-session-location"] == "/v1/realtime/calls/rt_test"
    assert response.text == "v=0\r\nanswer"
    assert captured["headers"] == {"Authorization": "Bearer test-key"}
    assert captured["files"]["sdp"][1] == "v=0"
