"""知识库仓储 + 检索的集成测试（需要数据库；embedding 用 hash 实现）。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from uuid import uuid4

import asyncpg
import pytest

from gfc_agent.config import Settings
from gfc_agent.rag.embedding import HashEmbedder
from gfc_agent.rag.pgvector import to_pgvector
from gfc_agent.rag.retriever import retrieve
from gfc_agent.storage.repos import knowledge

pytestmark = pytest.mark.integration

CHUNK_A = "【测试手册 > 退款】退款审核通过后原路退回，微信 1–3 个工作日。"
CHUNK_B = "【测试手册 > 发货】下单后 24 小时内发货，偏远地区顺延 2–3 天。"


@pytest.fixture
async def kb_doc(pool: asyncpg.Pool) -> AsyncIterator[str]:
    """建一篇两块的测试文档，结束后按 source 级联删除。"""
    source = f"test/{uuid4().hex}.md"
    embedder = HashEmbedder(dim=1024)
    vectors = await embedder.embed([CHUNK_A, CHUNK_B])
    async with pool.acquire() as conn, conn.transaction():
        doc_id = await knowledge.upsert_doc(
            conn,
            source=source,
            title="测试手册",
            content_hash=uuid4().hex,
            char_count=len(CHUNK_A) + len(CHUNK_B),
            chunk_count=2,
        )
        await knowledge.replace_chunks(
            conn,
            doc_id,
            [
                ("退款", CHUNK_A, to_pgvector(vectors[0])),
                ("发货", CHUNK_B, to_pgvector(vectors[1])),
            ],
        )
    try:
        yield source
    finally:
        await pool.execute("DELETE FROM knowledge_doc WHERE source = $1", source)


async def test_upsert_is_idempotent_by_source(pool: asyncpg.Pool, kb_doc: str) -> None:
    first = await knowledge.get_doc(pool, kb_doc)
    assert first is not None
    assert first["version"] == 1

    await knowledge.upsert_doc(
        pool,
        source=kb_doc,
        title="测试手册",
        content_hash="changed",
        char_count=1,
        chunk_count=0,
    )
    second = await knowledge.get_doc(pool, kb_doc)
    assert second is not None
    assert second["version"] == 2


async def test_retrieve_exact_text_scores_one(pool: asyncpg.Pool, kb_doc: str) -> None:
    settings = Settings(rag_enabled=True, embedding_provider="hash")
    result = await retrieve(
        pool,
        HashEmbedder(dim=1024),
        query=CHUNK_A,
        settings=settings,
    )
    assert not result.degraded
    assert result.hits
    assert result.hits[0].content == CHUNK_A
    assert result.hits[0].score > 0.99


async def test_retrieve_unrelated_returns_empty(pool: asyncpg.Pool, kb_doc: str) -> None:
    settings = Settings(rag_enabled=True, embedding_provider="hash")
    result = await retrieve(
        pool,
        HashEmbedder(dim=1024),
        query="完全无关的问题：今天天气怎么样",
        settings=settings,
    )
    # 向量零命中后走全文；中文 simple 分词基本也不会命中 → 空列表
    assert result.hits == []


async def test_replace_chunks_drops_old(pool: asyncpg.Pool, kb_doc: str) -> None:
    doc = await knowledge.get_doc(pool, kb_doc)
    assert doc is not None
    vector = await HashEmbedder(dim=1024).embed_one("新内容")
    count = await knowledge.replace_chunks(
        pool, doc["id"], [(None, "【测试手册】新内容", to_pgvector(vector))]
    )
    assert count == 1
    rows = await pool.fetch(
        "SELECT count(*) AS n FROM knowledge_chunk WHERE doc_id = $1", doc["id"]
    )
    assert rows[0]["n"] == 1
