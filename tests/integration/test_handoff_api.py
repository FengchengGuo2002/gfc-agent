"""坐席接口：鉴权、入队、队列、接单独占。"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from gfc_agent.agent.runtime import Runtime
from gfc_agent.api.app import create_app
from gfc_agent.config import get_settings

pytestmark = pytest.mark.integration

API_KEY = "test-key"
HEADERS = {"X-API-Key": API_KEY}


@pytest.fixture
def client(fake_runtime: Runtime, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("GFC_API_KEY", API_KEY)
    get_settings.cache_clear()
    app = create_app(runtime=fake_runtime)
    with TestClient(app) as test_client:
        state = getattr(test_client.app, "state", None)
        if state is None or state.db is None:
            pytest.skip("数据库不可用（先运行 scripts\\db.ps1 start）")
        yield test_client
    get_settings.cache_clear()


def _new_session(client: TestClient) -> str:
    resp = client.post("/v1/sessions", json={"channel": "web"})
    assert resp.status_code == 201
    return str(resp.json()["id"])


def test_enqueue_creates_queued_handoff(client: TestClient) -> None:
    sid = _new_session(client)
    resp = client.post(f"/v1/sessions/{sid}/handoff", json={"reason": "我要投诉"})
    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "queued"
    assert body["priority"] == 1

    listed = client.get("/v1/handoffs?status=queued", headers=HEADERS)
    assert listed.status_code == 200
    assert any(item["id"] == body["id"] for item in listed.json()["items"])


def test_queue_requires_api_key(client: TestClient) -> None:
    resp = client.get("/v1/handoffs?status=queued")
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "UNAUTHORIZED"

    bad = client.get("/v1/handoffs?status=queued", headers={"X-API-Key": "wrong"})
    assert bad.status_code == 401


def test_accept_handoff_is_exclusive(client: TestClient) -> None:
    sid = _new_session(client)
    created = client.post(f"/v1/sessions/{sid}/handoff", json={"reason": "转人工"}).json()

    first = client.post(
        f"/v1/handoffs/{created['id']}/accept",
        json={"assignee": "seat-1"},
        headers=HEADERS,
    )
    assert first.status_code == 200
    assert first.json()["status"] == "accepted"
    assert first.json()["assignee"] == "seat-1"

    second = client.post(
        f"/v1/handoffs/{created['id']}/accept",
        json={"assignee": "seat-2"},
        headers=HEADERS,
    )
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "HANDOFF_ALREADY_TAKEN"


def test_accept_unknown_handoff_returns_409(client: TestClient) -> None:
    resp = client.post(
        "/v1/handoffs/00000000-0000-0000-0000-000000000000/accept",
        json={"assignee": "seat-1"},
        headers=HEADERS,
    )
    assert resp.status_code == 409
