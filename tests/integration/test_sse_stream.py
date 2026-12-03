"""SSE：事件类型、id 单调、游标续传。"""

from __future__ import annotations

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


def _read_events(client: TestClient, url: str, *, stop_after: str) -> list[dict[str, str]]:
    """读到 stop_after 事件为止；注释心跳行（以 : 开头）直接忽略。"""
    events: list[dict[str, str]] = []
    current: dict[str, str] = {}
    with client.stream("GET", url) as response:
        assert response.status_code == 200
        for raw in response.iter_lines():
            line = raw.rstrip("\r")
            if line == "":
                if current:
                    events.append(current)
                    if current.get("event") == stop_after:
                        return events
                    current = {}
                continue
            if line.startswith(":"):
                continue
            field, _, value = line.partition(":")
            current[field] = value.lstrip()
    return events


def _new_session_with_message(client: TestClient) -> str:
    sid = str(client.post("/v1/sessions", json={"channel": "web"}).json()["id"])
    client.post(f"/v1/sessions/{sid}/messages", json={"content": "你好"})
    return sid


def test_stream_yields_ack_delta_done(client: TestClient) -> None:
    sid = _new_session_with_message(client)
    events = _read_events(client, f"/v1/sessions/{sid}/stream", stop_after="done")
    types = [event.get("event") for event in events]
    assert types[0] == "ack"
    assert "delta" in types
    assert types[-1] == "done"

    ids = [int(event["id"]) for event in events if "id" in event]
    assert ids == sorted(ids)
    assert len(set(ids)) == len(ids)


def test_reconnect_continues_after_last_event_id(client: TestClient) -> None:
    sid = _new_session_with_message(client)
    first = _read_events(client, f"/v1/sessions/{sid}/stream", stop_after="ack")
    ack_id = int(first[-1]["id"])

    rest = _read_events(
        client, f"/v1/sessions/{sid}/stream?last_event_id={ack_id}", stop_after="done"
    )
    assert [event["event"] for event in rest][-1] == "done"
    assert all(int(event["id"]) > ack_id for event in rest)
