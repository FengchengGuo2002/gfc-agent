"""知识库仓储：文档元数据 + 切片。写入方只有 rag/ingest.py 一个。"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from uuid import UUID, uuid4

from gfc_agent.storage.db import Db


async def get_doc(db: Db, source: str) -> dict[str, Any] | None:
    row = await db.fetchrow(
        "SELECT id, source, title, content_hash, version, chunk_count "
        "FROM knowledge_doc WHERE source = $1",
        source,
    )
    return dict(row) if row is not None else None


async def upsert_doc(
    db: Db,
    *,
    source: str,
    title: str,
    content_hash: str,
    char_count: int,
    chunk_count: int,
    status: str = "indexed",
    meta: dict[str, Any] | None = None,
) -> UUID:
    """同 source 再来一次就 version+1；返回值是 doc id。"""
    row = await db.fetchrow(
        """
        INSERT INTO knowledge_doc
            (id, source, title, content_hash, char_count, chunk_count, status, meta)
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
        ON CONFLICT (source) DO UPDATE SET
            title        = EXCLUDED.title,
            content_hash = EXCLUDED.content_hash,
            version      = knowledge_doc.version + 1,
            char_count   = EXCLUDED.char_count,
            chunk_count  = EXCLUDED.chunk_count,
            status       = EXCLUDED.status,
            meta         = EXCLUDED.meta,
            updated_at   = now()
        RETURNING id
        """,
        uuid4(),
        source,
        title,
        content_hash,
        char_count,
        chunk_count,
        status,
        meta or {},
    )
    # return row["id"]
    return UUID(str(row["id"]))


async def replace_chunks(
    db: Db,
    doc_id: UUID,
    chunks: Sequence[tuple[str | None, str, str]],
) -> int:
    """整篇替换切片。chunks 每项是 (heading, content, vector_literal)。

    必须在事务里调用；调用方负责持有事务，避免「删了旧块、新块没写进去」。
    """
    await db.execute("DELETE FROM knowledge_chunk WHERE doc_id = $1", doc_id)
    for index, (heading, content, vector) in enumerate(chunks):
        await db.execute(
            """
            INSERT INTO knowledge_chunk
                (doc_id, chunk_index, heading, content, char_count, embedding)
            VALUES ($1, $2, $3, $4, $5, $6::vector)
            """,
            doc_id,
            index,
            heading,
            content,
            len(content),
            vector,
        )
    return len(chunks)


async def delete_missing_sources(db: Db, sources: Sequence[str]) -> int:
    """--prune：删掉磁盘上已不存在的文档，返回删除条数。"""
    rows = await db.fetch(
        "DELETE FROM knowledge_doc WHERE source <> ALL($1::text[]) RETURNING id",
        list(sources),
    )
    return len(rows)


async def list_missing_sources(db: Db, sources: Sequence[str]) -> list[str]:
    """--prune --dry-run：列出将被删除的文档（只查不删）。"""
    rows = await db.fetch(
        "SELECT source FROM knowledge_doc WHERE source <> ALL($1::text[]) ORDER BY source",
        list(sources),
    )
    return [str(row["source"]) for row in rows]


async def list_sources(db: Db) -> list[str]:
    rows = await db.fetch("SELECT source FROM knowledge_doc ORDER BY source")
    return [row["source"] for row in rows]
