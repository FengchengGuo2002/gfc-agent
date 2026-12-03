"""健康检查测试：用假 DB，不依赖真实数据库。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from gfc_agent.api.app import create_app
from gfc_agent.storage.db import DbProbe


class FakeDb:
    """实现 DbProbe 的假数据库。"""

    def __init__(self, *, ok: bool = True, vector: str | None = "0.6.2") -> None:
        self.ok = ok
        self.vector = vector
        self.connected = False

    async def connect(self) -> None:
        self.connected = True

    async def close(self) -> None:
        self.connected = False

    async def ping(self) -> bool:
        return self.ok

    async def vector_version(self) -> str | None:
        return self.vector


def _client(db: DbProbe) -> TestClient:
    return TestClient(create_app(db=db))


def test_healthz_ok() -> None:
    with _client(FakeDb()) as client:
        response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readyz_ok() -> None:
    with _client(FakeDb()) as client:
        response = client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"db": True, "vector": "0.6.2"}}


def test_readyz_db_down() -> None:
    with _client(FakeDb(ok=False)) as client:
        response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json()["status"] == "degraded"


def test_readyz_missing_vector_extension() -> None:
    with _client(FakeDb(vector=None)) as client:
        response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json()["checks"]["vector"] is None
