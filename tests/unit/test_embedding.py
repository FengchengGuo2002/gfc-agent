"""向量化测试：只测 hash 实现，openai 实现靠 P4-3 的 smoke 脚本验证。"""

from __future__ import annotations

import math

import pytest

from gfc_agent.rag.embedding import HashEmbedder


@pytest.mark.asyncio
async def test_hash_embedding_is_deterministic() -> None:
    embedder = HashEmbedder(dim=1024)
    first = await embedder.embed_one("发货时间")
    second = await embedder.embed_one("发货时间")
    assert first == second
    assert len(first) == 1024


@pytest.mark.asyncio
async def test_hash_embedding_is_l2_normalized() -> None:
    embedder = HashEmbedder(dim=1024)
    vector = await embedder.embed_one("退款到账时间")
    norm = math.sqrt(sum(value * value for value in vector))
    assert abs(norm - 1.0) < 1e-9


@pytest.mark.asyncio
async def test_different_text_different_vector() -> None:
    embedder = HashEmbedder(dim=1024)
    a, b = await embedder.embed(["发货", "退款"])
    assert a != b


@pytest.mark.asyncio
async def test_batch_returns_same_order() -> None:
    embedder = HashEmbedder(dim=1024)
    texts = ["甲", "乙", "丙"]
    vectors = await embedder.embed(texts)
    assert len(vectors) == 3
    assert vectors[1] == await embedder.embed_one("乙")
