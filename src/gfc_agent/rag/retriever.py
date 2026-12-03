"""检索：向量召回 + 阈值过滤，向量路失败时降级全文。

两条 SQL 的共用要点（设计文档 §7.4 的性能陷阱）：
- 距离计算与 ORDER BY/LIMIT 必须留在 CTE 内层，规划器才用得上 HNSW；
- score 阈值必须写在外层，写进内层会让 HNSW 失效、退化成全表扫描。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from gfc_agent.config import Settings
from gfc_agent.rag.embedding import Embedder
from gfc_agent.rag.pgvector import to_pgvector
from gfc_agent.storage.db import Db


@dataclass(frozen=True, slots=True)
class Hit:
    chunk_id: str
    title: str
    heading: str
    content: str
    score: float


@dataclass(frozen=True, slots=True)
class RetrievalResult:
    hits: list[Hit]
    degraded: bool = False


_VECTOR_SQL = """
WITH ranked AS (
    SELECT c.id::text                          AS chunk_id,
           d.title                             AS title,
           coalesce(c.heading, '')             AS heading,
           c.content                           AS content,
           1 - (c.embedding <=> $1::vector)     AS score
    FROM knowledge_chunk c
    JOIN knowledge_doc d ON d.id = c.doc_id
    WHERE d.status = 'indexed'
    ORDER BY c.embedding <=> $1::vector
    LIMIT $2
)
SELECT chunk_id, title, heading, content, score
FROM ranked
WHERE score >= $3
ORDER BY score DESC
LIMIT $4
"""

_FULLTEXT_SQL = """
WITH ranked AS (
    SELECT c.id::text                                                   AS chunk_id,
           d.title                                                      AS title,
           coalesce(c.heading, '')                                      AS heading,
           c.content                                                    AS content,
           ts_rank(to_tsvector('simple', c.content),
                   plainto_tsquery('simple', $1))                        AS score
    FROM knowledge_chunk c
    JOIN knowledge_doc d ON d.id = c.doc_id
    WHERE d.status = 'indexed'
      AND to_tsvector('simple', c.content) @@ plainto_tsquery('simple', $1)
    LIMIT $2
)
SELECT chunk_id, title, heading, content, score
FROM ranked
ORDER BY score DESC
LIMIT $3
"""


async def retrieve(
    db: Db,
    embedder: Embedder,
    *,
    query: str,
    settings: Settings,
) -> RetrievalResult:
    """向量优先；零命中时用全文再捞一次，并把 degraded 标出来。

    degraded=true 表示这次召回没有走语义，guard_out 应更保守（比如无引用时直接兜底）。
    """
    text = query.strip()
    if not text:
        return RetrievalResult(hits=[])

    vector = await embedder.embed_one(text)
    rows = await db.fetch(
        _VECTOR_SQL,
        to_pgvector(vector),
        settings.retrieval_candidates,
        settings.retrieval_min_score,
        settings.retrieval_top_k,
    )
    # hits = [_to_hit(row) for row in rows]
    # if hits:
    #     return RetrievalResult(hits=hits)
    hits = [_to_hit(row) for row in rows]
    if hits:
        return RetrievalResult(hits=_drop_weak(hits, settings))

    rows = await db.fetch(
        _FULLTEXT_SQL,
        text,
        settings.retrieval_candidates,
        settings.retrieval_top_k,
    )
    return RetrievalResult(hits=[_to_hit(row) for row in rows], degraded=True)


# 绝对阈值挡不住「全都 0.4~0.5」的噪声，再加一条相对下限：低于最高分 80% 的丢掉
_RELATIVE_FLOOR = 0.75


def _drop_weak(hits: list[Hit], settings: Settings) -> list[Hit]:
    if not hits:
        return hits
    best = max(hit.score for hit in hits)
    floor = max(settings.retrieval_min_score, best * _RELATIVE_FLOOR)
    kept = [hit for hit in hits if hit.score >= floor]
    return kept or hits[:1]  # 至少留一条，避免全被砍掉


def _to_hit(row: Any) -> Hit:
    return Hit(
        chunk_id=str(row["chunk_id"]),
        title=str(row["title"]),
        heading=str(row["heading"] or ""),
        content=str(row["content"]),
        score=float(row["score"]),
    )
