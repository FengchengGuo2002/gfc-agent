"""P3-1 自检：验证 key、网络、重试与流式是否通。

用法：uv run python scripts/llm_smoke.py
"""

from __future__ import annotations

import asyncio
import time

from openai.types.chat import ChatCompletionMessageParam

from gfc_agent.llm.budget import Budget
from gfc_agent.llm.client import complete, stream


async def main() -> None:
    budget = Budget(limit=12000)

    started = time.monotonic()
    messages: list[ChatCompletionMessageParam] = [{"role": "user", "content": "用一句话介绍你自己"}]
    result = await complete(messages, budget=budget)
    print(
        f"[complete] model={result.model} tokens={result.total_tokens} "
        f"latency={result.latency_ms}ms"
    )
    print(f"[complete] {result.text}")

    print("[stream] ", end="", flush=True)
    started = time.monotonic()
    chars = 0
    stream_messages: list[ChatCompletionMessageParam] = [
        {"role": "user", "content": "从 1 数到 5，只输出数字，用空格分隔"}
    ]
    async for text in stream(stream_messages, budget=budget):
        chars += len(text)
        print(text, end="", flush=True)
    elapsed = int((time.monotonic() - started) * 1000)
    print()
    print(f"[stream] chars={chars} elapsed={elapsed}ms")
    print(f"[budget] used={budget.used}/{budget.limit}")


if __name__ == "__main__":
    asyncio.run(main())
