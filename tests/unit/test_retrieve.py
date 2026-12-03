"""检索节点与出站护栏的单元测试：模型与数据库全部用假件。"""

from __future__ import annotations

from gfc_agent.agent import prompts
from gfc_agent.agent.deps import NodeDeps, RetrieveFn
from gfc_agent.agent.nodes import guard_out, retrieve
from gfc_agent.agent.state import Citation, Route, TurnState
from gfc_agent.config import get_settings
from gfc_agent.llm.budget import Budget
from gfc_agent.llm.client import LLMResult
from gfc_agent.rag.retriever import Hit, RetrievalResult
from gfc_agent.storage.db import Database, Db


async def _no_complete(*_: object, **__: object) -> LLMResult:
    raise AssertionError("检索与护栏都不应调用模型")


def _hit(chunk_id: str, heading: str, score: float) -> Hit:
    return Hit(
        chunk_id=chunk_id,
        title="常见问题",
        heading=heading,
        content=f"{heading}的正文",
        score=score,
    )


def _citation(kid: str, heading: str) -> Citation:
    return Citation(
        kid=kid,
        chunk_id=kid,
        title="常见问题",
        heading=heading,
        text=f"{heading}的正文",
        score=0.8,
    )


def _deps(retrieve_fn: RetrieveFn | None = None, *, rag_enabled: bool = True) -> NodeDeps:
    settings = get_settings().model_copy(update={"rag_enabled": rag_enabled})
    return NodeDeps(
        settings=settings,
        budget=Budget(limit=1000),
        complete=_no_complete,
        retrieve=retrieve_fn,
    )


def _state(draft: str, citations: list[Citation], route: Route = "consult") -> TurnState:
    return {"draft": draft, "citations": citations, "guard_flags": [], "route": route}


async def test_citations_numbered_by_score_order() -> None:
    async def fake_retrieve(**_: object) -> RetrievalResult:
        return RetrievalResult(hits=[_hit("28", "发货时间", 0.9), _hit("30", "运费规则", 0.7)])

    out = await retrieve.retrieve(
        {"route": "consult", "user_text": "多久发货", "guard_flags": []}, _deps(fake_retrieve)
    )
    citations = out["citations"]
    assert isinstance(citations, list)
    assert [item["kid"] for item in citations] == ["k1", "k2"]
    assert citations[0]["heading"] == "发货时间"


async def test_rag_disabled_returns_empty() -> None:
    out = await retrieve.retrieve(
        {"route": "consult", "user_text": "多久发货"}, _deps(rag_enabled=False)
    )
    assert out == {"citations": []}


async def test_retrieve_failure_is_flagged_not_raised() -> None:
    async def boom(**_: object) -> RetrievalResult:
        raise RuntimeError("pg down")

    out = await retrieve.retrieve(
        {"route": "consult", "user_text": "多久发货", "guard_flags": []}, _deps(boom)
    )
    assert out["citations"] == []
    flags = out["guard_flags"]
    assert isinstance(flags, list)
    assert "retrieve_failed" in flags


async def test_guard_out_keeps_valid_citation() -> None:
    draft = "下单后 24 小时内发货 [k1]。"
    out = await guard_out.guard_out(_state(draft, [_citation("k1", "发货时间")]), _deps())
    assert out["draft"] == draft
    assert out["guard_flags"] == []
    assert out["blocked"] is False


async def test_guard_out_replaces_answer_without_citation() -> None:
    out = await guard_out.guard_out(
        _state("下单后 24 小时内发货。", [_citation("k1", "发货时间")]), _deps()
    )
    assert out["draft"] == prompts.load("fallback")
    flags = out["guard_flags"]
    assert isinstance(flags, list)
    assert "missing_citation" in flags


async def test_guard_out_strips_unknown_kid() -> None:
    out = await guard_out.guard_out(
        _state("见 [k9] 的说明，共 3 天。", [_citation("k1", "发货时间")]), _deps()
    )
    assert "[k9]" not in str(out["draft"])
    flags = out["guard_flags"]
    assert isinstance(flags, list)
    assert "citation_invalid" in flags


def test_database_satisfies_db_protocol() -> None:
    assert isinstance(Database(get_settings()), Db)


async def test_retrieve_skips_for_order_route() -> None:
    called = False

    async def fake_retrieve(*_: object, **__: object) -> RetrievalResult:
        nonlocal called
        called = True
        return RetrievalResult(hits=[_hit("c1", "发货时间", 0.8)])

    out = await retrieve.retrieve(
        {"route": "order", "user_text": "我的快递到哪了", "guard_flags": []},
        _deps(fake_retrieve),
    )
    assert out == {}
    assert called is False


async def test_guard_out_ignores_citation_for_order() -> None:
    out = await guard_out.guard_out(
        _state(
            "你的订单已发货，运单号 SF1234567890。",
            [_citation("k1", "发货时间")],
            route="order",
        ),
        _deps(),
    )
    assert out["blocked"] is False
    assert out["guard_flags"] == []
