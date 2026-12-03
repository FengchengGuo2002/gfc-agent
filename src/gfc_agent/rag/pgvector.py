"""pgvector 字面量：不去依赖 pgvector 的 asyncpg codec，参数按文本传、SQL 里强转。"""

from __future__ import annotations

from collections.abc import Sequence


def to_pgvector(values: Sequence[float]) -> str:
    """把向量转成 '[0.1,0.2,...]'，供 $n::vector 使用。"""
    return "[" + ",".join(f"{value:.7f}" for value in values) + "]"
