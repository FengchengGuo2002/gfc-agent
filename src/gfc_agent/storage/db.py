"""PostgreSQL 连接池封装（asyncpg）。"""

from __future__ import annotations

import json
from typing import Any, Protocol, runtime_checkable

import asyncpg

from gfc_agent.config import Settings


@runtime_checkable
class DbProbe(Protocol):
    """连接生命周期与健康检查的最小接口；测试用例子实现。"""

    async def connect(self) -> None: ...

    async def close(self) -> None: ...

    async def ping(self) -> bool: ...

    async def vector_version(self) -> str | None: ...


@runtime_checkable
class Db(Protocol):
    """仓储层依赖的最小数据库接口：asyncpg 的 Pool 与 Connection 都满足。

    只声明仓储用到的方法，参数与返回值保持宽松（底层驱动本身无类型信息）。
    """

    async def fetchrow(self, query: str, *args: Any) -> Any: ...

    async def fetch(self, query: str, *args: Any) -> Any: ...

    async def fetchval(self, query: str, *args: Any) -> Any: ...

    async def execute(self, query: str, *args: Any) -> Any: ...


async def init_connection(conn: asyncpg.Connection) -> None:
    """为每条新连接注册 json/jsonb 编解码器。

    asyncpg 默认把 json/jsonb 当字符串返回。不注册 codec 的话，
    payload/meta/citations 全是 str，调用点到处要 json.loads，漏一处就是隐蔽 bug。
    写入侧同理：codec 的 encoder 负责把 dict 序列化，不用手拼 json 串。
    """
    for type_name in ("json", "jsonb"):
        await conn.set_type_codec(
            type_name,
            schema="pg_catalog",
            encoder=json.dumps,
            decoder=json.loads,
        )


def dsn_for_asyncpg(url: str) -> str:
    """asyncpg 只认 postgresql://，去掉 SQLAlchemy 的 +asyncpg 标记。"""
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


class Database:
    """asyncpg 连接池的薄封装，所有 SQL 都经由此对象。"""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._pool: asyncpg.Pool | None = None

    async def connect(self) -> None:
        self._pool = await asyncpg.create_pool(
            dsn=dsn_for_asyncpg(self._settings.database_url),
            min_size=1,
            max_size=10,
            timeout=3.0,
            command_timeout=10.0,
            init=init_connection,
        )

    async def close(self) -> None:
        pool, self._pool = self._pool, None
        if pool is not None:
            await pool.close()

    async def ping(self) -> bool:
        try:
            await self.pool.fetchval("SELECT 1")
        except Exception:
            return False
        return True

    async def vector_version(self) -> str | None:
        try:
            version = await self.pool.fetchval(
                "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
            )
        except Exception:
            return None
        return str(version) if version is not None else None

    @property
    def pool(self) -> asyncpg.Pool:
        if self._pool is None:
            raise RuntimeError("数据库连接池未初始化")
        return self._pool

    # —— Db 协议：让 Database 可以直接当数据源用，调用方不必到处 .pool ——
    async def fetchrow(self, query: str, *args: Any) -> Any:
        return await self.pool.fetchrow(query, *args)

    async def fetch(self, query: str, *args: Any) -> Any:
        return await self.pool.fetch(query, *args)

    async def fetchval(self, query: str, *args: Any) -> Any:
        return await self.pool.fetchval(query, *args)

    async def execute(self, query: str, *args: Any) -> Any:
        return await self.pool.execute(query, *args)
