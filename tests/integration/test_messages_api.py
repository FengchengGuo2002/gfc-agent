"""消息接口：202、幂等、404、消息列表。"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from gfc_agent.agent.runtime import Runtime
from gfc_agent.api.app import create_app

pytestmark = pytest.mark.integration


@pytest.fixture
def client(fake_runtime: Runtime) -> Iterator[TestClient]:
    app = create_app(runtime=fake_runtime)
    with TestClient(app) as test_client:
        state = getattr(test_client.app, "state", None)
        if state is None or state.db is None:
            pytest.skip("数据库不可用（先运行 scripts\\db.ps1 start）")
        yield test_client


def _new_session(client: TestClient) -> str:
    resp = client.post("/v1/sessions", json={"channel": "web"})
    assert resp.status_code == 201
    return str(resp.json()["id"])


def test_create_and_get_session(client: TestClient) -> None:
    sid = _new_session(client)
    resp = client.get(f"/v1/sessions/{sid}")
    assert resp.status_code == 200
    assert resp.json()["status"] == "active"


def test_post_message_returns_202(client: TestClient) -> None:
    sid = _new_session(client)
    resp = client.post(f"/v1/sessions/{sid}/messages", json={"content": "你好"})
    assert resp.status_code == 202
    body = resp.json()
    assert body["status"] == "processing"
    assert body["stream_url"] == f"/v1/sessions/{sid}/stream"


def test_duplicate_client_msg_id_returns_same_reply(client: TestClient) -> None:
    sid = _new_session(client)
    cid = str(uuid.uuid4())
    payload = {"content": "订单到哪了", "client_msg_id": cid}
    first = client.post(f"/v1/sessions/{sid}/messages", json=payload).json()
    second = client.post(f"/v1/sessions/{sid}/messages", json=payload).json()
    assert first["message_id"] == second["message_id"]


def test_unknown_session_is_404(client: TestClient) -> None:
    resp = client.post(f"/v1/sessions/{uuid.uuid4()}/messages", json={"content": "hi"})
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "SESSION_NOT_FOUND"


def test_messages_are_listed(client: TestClient) -> None:
    sid = _new_session(client)
    client.post(f"/v1/sessions/{sid}/messages", json={"content": "你好"})
    resp = client.get(f"/v1/sessions/{sid}/messages")
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert any(item["role"] == "user" for item in items)


async def test_new_session_has_greeting(client: TestClient) -> None:
    resp = client.post("/v1/sessions", json={"channel": "web"})
    assert resp.status_code == 201
    sid = resp.json()["id"]
    assert resp.json()["last_seq"] == 1

    page = client.get(f"/v1/sessions/{sid}/messages").json()
    assert [m["role"] for m in page["items"]] == ["assistant"]
    assert "客服助手" in page["items"][0]["content"]
