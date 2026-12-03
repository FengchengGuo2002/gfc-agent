"""进程内计数器：/metrics 暴露 Prometheus 文本格式。

刻意不引 prometheus_client：单进程、指标只有 4 个，
自己维护 Counter 即可，少一个依赖也少一处版本约束。
"""

from __future__ import annotations

from collections import Counter

KNOWN: tuple[str, ...] = (
    "sse_reconnect_total",
    "handoff_timeout_total",
    "verify_lock_total",
    "kb_ingest_docs_total",
)

_HELP: dict[str, str] = {
    "sse_reconnect_total": "带 last_event_id 重连的 SSE 连接数",
    "handoff_timeout_total": "超时未接单而建工单的转人工单数",
    "verify_lock_total": "身份核验触发锁定的次数",
    "kb_ingest_docs_total": "成功入库的知识文档篇数",
}

_counters: Counter[str] = Counter()


def inc(name: str, value: int = 1) -> None:
    """累加已知计数器；名字拼错直接抛错，不静默丢指标。"""
    if name not in KNOWN:
        raise KeyError(f"未知指标: {name}")
    _counters[name] += value


def snapshot() -> dict[str, int]:
    return {name: _counters[name] for name in KNOWN}


def reset() -> None:
    _counters.clear()


def render() -> str:
    """Prometheus 文本格式：每个指标三行（HELP / TYPE / 值）。"""
    lines: list[str] = []
    for name in KNOWN:
        lines.append(f"# HELP {name} {_HELP[name]}")
        lines.append(f"# TYPE {name} counter")
        lines.append(f"{name} {_counters[name]}")
    return "\n".join(lines) + "\n"
