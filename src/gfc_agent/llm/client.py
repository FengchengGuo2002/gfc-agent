"""模型网关：全项目唯一允许直接调用模型的出口（设计文档 §7.8）。

约定：
- 429 / 5xx / 连接错误 / 超时 按 1s→2s→4s 重试，最多 3 次；其余 4xx 立即失败；
- 连接超时 10s、读取超时 30s、流式首包 8s（均来自 Settings）；
- 主 tier 失败后按 GFC_MODEL_FALLBACK 继续试；
- 每次调用都记账 token，超预算抛 BudgetExceeded；
- 业务代码禁止直接 new AsyncOpenAI。
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncGenerator, AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Any

# import httpx
import httpx2
import structlog
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    RateLimitError,
)
from openai.types.chat import ChatCompletionMessageParam

from gfc_agent.config import get_settings
from gfc_agent.errors import AppError, ErrorCode
from gfc_agent.llm import router
from gfc_agent.llm.budget import Budget

logger = structlog.get_logger(__name__)

RETRY_DELAYS = (1.0, 2.0, 4.0)
_RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})

_client: AsyncOpenAI | None = None


@dataclass(slots=True)
class LLMResult:
    text: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    finish_reason: str | None = None
    latency_ms: int = 0

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


def get_client() -> AsyncOpenAI:
    """进程内单例；未配置 key 时给出可执行的提示，而不是一句 401。"""
    global _client
    if _client is None:
        settings = get_settings()
        if not settings.llm_api_key:
            raise AppError(
                ErrorCode.INTERNAL,
                "未配置 GFC_LLM_API_KEY，请先在 .env 中填入模型密钥",
            )
        _client = AsyncOpenAI(
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key,
            max_retries=0,  # 重试策略由本模块统一控制
            timeout=httpx2.Timeout(
                settings.llm_timeout_s,
                connect=settings.llm_connect_timeout_s,
            ),
        )
    return _client


def reset_client() -> None:
    """测试用：改完配置重建连接。"""
    global _client
    _client = None


async def complete(
    messages: Sequence[ChatCompletionMessageParam],
    *,
    model: str | None = None,
    tier: router.Tier = "main",
    temperature: float = 0.2,
    tools: list[dict[str, Any]] | None = None,
    response_format: dict[str, Any] | None = None,
    budget: Budget | None = None,
) -> LLMResult:
    """一次性取回完整回答（非流式）。"""
    started = time.monotonic()
    last_exc: Exception | None = None
    for candidate in router.candidates(tier, model):
        for delay in (0.0, *RETRY_DELAYS):
            if delay:
                await asyncio.sleep(delay)
            payload = _payload(candidate, messages, temperature, tools, response_format)
            try:
                resp: Any = await get_client().chat.completions.create(**payload)
            except Exception as exc:
                if not _retryable(exc):
                    raise _to_app_error(exc) from exc
                last_exc = exc
                logger.warning("llm_retry", model=candidate, error=str(exc))
                continue
            result = _to_result(resp, candidate, started)
            if budget is not None:
                budget.charge(result.total_tokens or _estimate_tokens(result.text))
            return result
    raise _exhausted(last_exc)


async def stream(
    messages: Sequence[ChatCompletionMessageParam],
    *,
    model: str | None = None,
    tier: router.Tier = "main",
    temperature: float = 0.2,
    budget: Budget | None = None,
) -> AsyncIterator[str]:
    """流式产出增量文本；重试只发生在首包之前，已吐出的字不会重来。"""
    settings = get_settings()
    last_exc: Exception | None = None
    for candidate in router.candidates(tier, model):
        for delay in (0.0, *RETRY_DELAYS):
            if delay:
                await asyncio.sleep(delay)
            agen = _stream_once(candidate, messages, temperature, budget)
            try:
                first = await asyncio.wait_for(
                    anext(agen), timeout=settings.llm_first_token_timeout_s
                )
            except StopAsyncIteration:
                return
            except Exception as exc:
                await agen.aclose()
                if not _retryable(exc):
                    raise _to_app_error(exc) from exc
                last_exc = exc
                logger.warning("llm_stream_retry", model=candidate, error=str(exc))
                continue
            yield first
            try:
                async for text in agen:
                    yield text
            finally:
                await agen.aclose()
            return
    raise _exhausted(last_exc)


def _payload(
    model: str,
    messages: Sequence[ChatCompletionMessageParam],
    temperature: float,
    tools: list[dict[str, Any]] | None,
    response_format: dict[str, Any] | None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": model,
        "messages": list(messages),
        "temperature": temperature,
    }
    if tools:
        payload["tools"] = tools
    if response_format:
        payload["response_format"] = response_format
    return payload


async def _stream_once(
    model: str,
    messages: Sequence[ChatCompletionMessageParam],
    temperature: float,
    budget: Budget | None,
) -> AsyncGenerator[str, None]:
    payload = _payload(model, messages, temperature, None, None)
    payload["stream"] = True
    stream_obj: Any = await get_client().chat.completions.create(**payload)
    try:
        async for chunk in stream_obj:
            choices = getattr(chunk, "choices", None) or []
            if not choices:
                continue
            text = getattr(choices[0].delta, "content", None)
            if not text:
                continue
            if budget is not None:
                budget.charge(_estimate_tokens(text))
            yield text
    finally:
        close = getattr(stream_obj, "close", None)
        if close is not None:
            await close()


def _to_result(resp: Any, model: str, started: float) -> LLMResult:
    choice = resp.choices[0]
    usage = getattr(resp, "usage", None)
    return LLMResult(
        text=choice.message.content or "",
        model=getattr(resp, "model", None) or model,
        prompt_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
        completion_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
        finish_reason=choice.finish_reason,
        latency_ms=int((time.monotonic() - started) * 1000),
    )


def _estimate_tokens(text: str) -> int:
    """流式没有 usage 时的粗估：中文约 1 token/字，英文约 1 token/4 字符。"""
    return max(len(text) // 2, 1)


def _retryable(exc: Exception) -> bool:
    if isinstance(exc, APIConnectionError | APITimeoutError | TimeoutError):
        return True
    if isinstance(exc, RateLimitError):
        return True
    if isinstance(exc, APIStatusError):
        return exc.status_code in _RETRYABLE_STATUS
    return False


def _to_app_error(exc: Exception) -> AppError:
    if isinstance(exc, APITimeoutError | TimeoutError):
        return AppError(ErrorCode.LLM_TIMEOUT, "模型响应超时，请稍后重试")
    if isinstance(exc, RateLimitError):
        return AppError(ErrorCode.RATE_LIMITED, "模型限流，请稍后重试")
    if isinstance(exc, APIStatusError):
        if exc.status_code in (401, 403):
            return AppError(ErrorCode.INTERNAL, "模型密钥无效或无权限（检查 GFC_LLM_API_KEY）")
        return AppError(ErrorCode.INTERNAL, f"模型调用失败（HTTP {exc.status_code}）")
    return AppError(ErrorCode.INTERNAL, f"模型调用失败：{exc}")


def _exhausted(last_exc: Exception | None) -> AppError:
    if isinstance(last_exc, APITimeoutError | TimeoutError):
        return AppError(ErrorCode.LLM_TIMEOUT, "模型连续超时，请稍后重试")
    if isinstance(last_exc, RateLimitError):
        return AppError(ErrorCode.RATE_LIMITED, "模型持续限流，请稍后重试")
    return AppError(ErrorCode.INTERNAL, "模型调用失败，请稍后重试")
