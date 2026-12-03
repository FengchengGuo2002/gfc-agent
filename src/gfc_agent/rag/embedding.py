"""向量化：两套实现共用 Embedder 协议，CI 不依赖外网。

- OpenAIEmbedder：任何 OpenAI 兼容的 /embeddings 接口（默认硅基流动 BAAI/bge-m3）
- HashEmbedder：确定性伪向量，仅供测试与无网环境，**没有语义检索能力**
"""

from __future__ import annotations

import asyncio
import hashlib
import math
from collections.abc import Sequence
from typing import Any, Protocol

import httpx

from gfc_agent.config import Settings

_RETRY_DELAYS = (1.0, 2.0, 4.0)


class EmbeddingError(RuntimeError):
    """向量化失败（网络、鉴权、维度不符）。"""


class Embedder(Protocol):
    dim: int

    async def embed(self, texts: Sequence[str]) -> list[list[float]]: ...

    async def embed_one(self, text: str) -> list[float]: ...


class HashEmbedder:
    """确定性伪向量：同文本恒定同向量，L2 归一化。仅供测试/离线。"""

    def __init__(self, dim: int = 1024) -> None:
        self.dim = dim

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._one(text) for text in texts]

    async def embed_one(self, text: str) -> list[float]:
        return self._one(text)

    def _one(self, text: str) -> list[float]:
        seed = hashlib.sha256(text.encode("utf-8")).digest()
        values: list[float] = []
        counter = 0
        while len(values) < self.dim:
            block = hashlib.sha256(seed + counter.to_bytes(4, "big")).digest()
            values.extend((byte - 127.5) / 127.5 for byte in block)
            counter += 1
        vector = values[: self.dim]
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        return [value / norm for value in vector]


class OpenAIEmbedder:
    """OpenAI 兼容 /embeddings：自动分批、指数退避、L2 归一化。"""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        dim: int,
        batch_size: int,
        timeout_s: float = 30.0,
    ) -> None:
        self.dim = dim
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._model = model
        self._batch_size = max(1, batch_size)
        self._timeout_s = timeout_s

        if not api_key:
            raise EmbeddingError("GFC_EMBEDDING_API_KEY 为空")
        if not api_key.isascii():
            raise EmbeddingError("GFC_EMBEDDING_API_KEY 含非 ASCII 字符，检查 .env 是否还是占位符")

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self._batch_size):
            batch = list(texts[start : start + self._batch_size])
            vectors.extend(await self._embed_batch(batch))
        return vectors

    # embed_one 返回 list[float]：直接承诺“输入一条字符串，输出一维向量”。
    async def embed_one(self, text: str) -> list[float]:
        vectors = await self.embed([text])
        return vectors[0]

    async def _embed_batch(self, batch: list[str]) -> list[list[float]]:
        """
        调用 /embeddings 接口，指数退避重试，返回 L2 归一化向量。
        """
        payload: dict[str, Any] = {"model": self._model, "input": batch}
        headers = {"Authorization": f"Bearer {self._api_key}"}
        last_error: Exception | None = None
        for delay in (0.0, *_RETRY_DELAYS):
            if delay:
                await asyncio.sleep(delay)
            try:
                async with httpx.AsyncClient(timeout=self._timeout_s) as client:
                    response = await client.post(
                        f"{self._base_url}/embeddings", json=payload, headers=headers
                    )
                if response.status_code >= 500 or response.status_code == 429:
                    last_error = EmbeddingError(f"embedding 上游 {response.status_code}")
                    continue
                if response.status_code >= 400:
                    raise EmbeddingError(
                        f"embedding 调用失败 {response.status_code}: {response.text[:200]}"
                    )
                return self._parse(response.json())
            except httpx.HTTPError as exc:  # 连接/超时类错误可重试
                last_error = exc
        raise EmbeddingError(f"embedding 重试耗尽: {last_error}")

    def _parse(self, payload: Any) -> list[list[float]]:
        """
        Embedding API 响应的安全解析、顺序还原、维度校验与 L2 归一化
        期望响应结构：
        {
            "object": "list",
            "data": [
                {"object": "embedding", "index": 0, "embedding": [0.1, 0.2, ...]},
                {"object": "embedding", "index": 1, "embedding": [0.3, 0.4, ...]},
                ...
            ]
        }
        """
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, list) or not data:
            raise EmbeddingError("embedding 响应缺少 data")
        ordered = sorted(data, key=lambda item: item.get("index", 0))
        vectors: list[list[float]] = []
        for item in ordered:
            raw = item.get("embedding")
            if not isinstance(raw, list) or len(raw) != self.dim:
                raise EmbeddingError(f"向量维度不符：期望 {self.dim}")
            vector = [float(value) for value in raw]
            norm = math.sqrt(sum(value * value for value in vector)) or 1.0
            vectors.append([value / norm for value in vector])
        return vectors


def get_embedder(settings: Settings) -> Embedder:
    """按配置选择实现；配置已由 Settings 校验，这里只做分派。"""
    if settings.embedding_provider == "hash":
        return HashEmbedder(dim=settings.embedding_dim)
    return OpenAIEmbedder(
        base_url=settings.embedding_base_url,
        api_key=settings.embedding_api_key,
        model=settings.embedding_model,
        dim=settings.embedding_dim,
        batch_size=settings.embedding_batch_size,
    )
