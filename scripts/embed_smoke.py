"""验证 embedding 配置：维度、单次延迟、语义排序是否合理。

先跑这个，再跑 ingest；否则入库跑到第 3 篇才报鉴权失败，前功尽弃。
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Sequence

from gfc_agent.config import get_settings
from gfc_agent.rag.embedding import Embedder, get_embedder


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


async def main() -> None:
    settings = get_settings()
    embedder: Embedder = get_embedder(settings)
    query = "退款多久能到账"
    candidates = [
        "退款审核通过后原路退回：微信 1–3 个工作日，银行卡 3–7 个工作日。",
        "下单后 24 小时内发货，偏远地区顺延 2–3 天。",
        "支持电子发票，发货后 3 个工作日内开具。",
    ]

    started = time.perf_counter()
    query_vector = await embedder.embed_one(query)
    elapsed_ms = (time.perf_counter() - started) * 1000
    vectors = await embedder.embed(candidates)

    print(f"model={settings.embedding_model} dim={len(query_vector)} cost={elapsed_ms:.0f}ms")
    scored = sorted(
        (
            (_cosine(query_vector, vector), text)
            for vector, text in zip(vectors, candidates, strict=True)
        ),
        reverse=True,
    )
    for score, text in scored:
        print(f"  {score:.4f}  {text}")


if __name__ == "__main__":
    asyncio.run(main())
