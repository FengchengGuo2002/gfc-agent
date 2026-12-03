"""统一错误模型：错误码对齐文档 §8.4。"""

from __future__ import annotations

from enum import StrEnum


class ErrorCode(StrEnum):
    """§8.4 错误码。后三条是扩展项（文档未列，P2 起使用）。"""

    SESSION_NOT_FOUND = "SESSION_NOT_FOUND"
    SESSION_CLOSED = "SESSION_CLOSED"
    RATE_LIMITED = "RATE_LIMITED"
    DUPLICATE_MESSAGE = "DUPLICATE_MESSAGE"
    VERIFY_REQUIRED = "VERIFY_REQUIRED"
    VERIFY_LOCKED = "VERIFY_LOCKED"
    LLM_TIMEOUT = "LLM_TIMEOUT"
    LLM_BUDGET_EXCEEDED = "LLM_BUDGET_EXCEEDED"
    TOOL_ERROR = "TOOL_ERROR"
    CONTEXT_OVERFLOW = "CONTEXT_OVERFLOW"
    GUARDRAIL_BLOCKED = "GUARDRAIL_BLOCKED"
    STREAM_EXPIRED = "STREAM_EXPIRED"
    STREAM_SLOW = "STREAM_SLOW"
    HANDOFF_ALREADY_TAKEN = "HANDOFF_ALREADY_TAKEN"
    INTERNAL = "INTERNAL"

    # 扩展
    SESSION_BUSY = "SESSION_BUSY"
    VERIFY_FAILED = "VERIFY_FAILED"
    MESSAGE_TOO_LONG = "MESSAGE_TOO_LONG"
    UNAUTHORIZED = "UNAUTHORIZED"


_RETRYABLE: frozenset[ErrorCode] = frozenset(
    {
        ErrorCode.RATE_LIMITED,
        ErrorCode.DUPLICATE_MESSAGE,
        ErrorCode.LLM_TIMEOUT,
        ErrorCode.TOOL_ERROR,
        ErrorCode.STREAM_SLOW,
        ErrorCode.INTERNAL,
    }
)

_HTTP_STATUS: dict[ErrorCode, int] = {
    ErrorCode.SESSION_NOT_FOUND: 404,
    ErrorCode.SESSION_CLOSED: 409,
    ErrorCode.SESSION_BUSY: 409,
    ErrorCode.HANDOFF_ALREADY_TAKEN: 409,
    ErrorCode.RATE_LIMITED: 429,
    ErrorCode.VERIFY_LOCKED: 429,
    ErrorCode.VERIFY_REQUIRED: 403,
    ErrorCode.VERIFY_FAILED: 401,
    ErrorCode.UNAUTHORIZED: 401,
    ErrorCode.LLM_TIMEOUT: 504,
    ErrorCode.MESSAGE_TOO_LONG: 413,
}


class AppError(Exception):
    """业务错误：HTTP 状态码与 retryable 由错误码推导，调用点只关心语义。"""

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        *,
        details: dict[str, object] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}

    @property
    def http_status(self) -> int:
        return _HTTP_STATUS.get(self.code, 400)

    @property
    def retryable(self) -> bool:
        return self.code in _RETRYABLE

    def to_payload(self, trace_id: str | None = None) -> dict[str, object]:
        return {
            "error": {
                "code": str(self.code),
                "message": self.message,
                "retryable": self.retryable,
                "details": self.details,
                "trace_id": trace_id,
            }
        }
