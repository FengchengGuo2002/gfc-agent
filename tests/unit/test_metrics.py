"""P7 指标计数器：累加、快照、渲染格式。"""

from __future__ import annotations

import pytest

from gfc_agent.observability import metrics


def test_inc_and_snapshot() -> None:
    metrics.reset()
    metrics.inc("kb_ingest_docs_total")
    metrics.inc("kb_ingest_docs_total", 2)
    assert metrics.snapshot()["kb_ingest_docs_total"] == 3


def test_unknown_name_rejected() -> None:
    with pytest.raises(KeyError):
        metrics.inc("no_such_metric")


def test_render_lists_all_known_metrics() -> None:
    metrics.reset()
    metrics.inc("verify_lock_total")
    text = metrics.render()
    for name in metrics.KNOWN:
        assert f"# TYPE {name} counter" in text
    assert "verify_lock_total 1" in text
    assert text.endswith("\n")


def test_reset_zeroes_counters() -> None:
    metrics.inc("sse_reconnect_total", 5)
    metrics.reset()
    assert metrics.snapshot()["sse_reconnect_total"] == 0
