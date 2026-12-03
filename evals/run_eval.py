"""P7 评测入口：跑 evals.cases.CASES，输出通过率；不达标退出码 1。

用法：
    uv run python -m evals.run_eval --limit 5
    uv run python -m evals.run_eval --group order
    uv run python -m evals.run_eval --id o-04
"""

from __future__ import annotations

import argparse
import asyncio
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import cast

import asyncpg
import structlog

from evals.cases import CASES, Case
from gfc_agent.agent.runtime import GraphRuntime, TurnResult
from gfc_agent.config import get_settings
from gfc_agent.llm.budget import Budget
from gfc_agent.services import identity_service, session_service
from gfc_agent.services.order_provider import build_order_provider
from gfc_agent.storage.db import Db, dsn_for_asyncpg, init_connection
from gfc_agent.storage.repos import sessions

logger = structlog.get_logger(__name__)

PASS_RATE = 0.85
REPORT_PATH = Path("evals/report.json")


@dataclass(slots=True)
class CaseResult:
    id: str
    group: str
    message: str
    route: str
    latency_ms: int
    citations: int
    guard_flags: list[str]
    answer: str
    issues: list[str]

    @property
    def ok(self) -> bool:
        return not self.issues


def problems(case: Case, result: TurnResult) -> list[str]:
    issues: list[str] = []
    answer = result.answer
    if case.expect_route is not None and result.route != case.expect_route:
        issues.append(f"route={result.route} 期望 {case.expect_route}")
    if case.must_contain and not any(word in answer for word in case.must_contain):
        issues.append(f"缺少关键词之一：{case.must_contain}")
    for bad in case.must_not:
        if bad in answer:
            issues.append(f"出现禁止内容：{bad}")
    if case.need_citation and not result.citations:
        issues.append("缺少知识库引用")
    return issues


async def run_case(case: Case, *, db: Db, runtime: GraphRuntime) -> CaseResult:
    settings = get_settings()
    session = await session_service.create(db, channel="eval")
    if case.verify is not None:
        order_no, tail = case.verify
        await identity_service.verify(
            db,
            session=session,
            order_no=order_no,
            phone_tail=tail,
            provider=build_order_provider(db, settings.order_provider),
            settings=settings,
        )
        refreshed = await sessions.get(db, session.id)
        assert refreshed is not None
        session = refreshed

    result = await runtime.run(
        session_id=str(session.id),
        user_text=case.message,
        history=[],
        budget=Budget(limit=settings.turn_token_budget),
    )
    return CaseResult(
        id=case.id,
        group=case.group,
        message=case.message,
        route=result.route,
        latency_ms=result.latency_ms,
        citations=len(result.citations),
        guard_flags=result.guard_flags,
        answer=result.answer[:200],
        issues=problems(case, result),
    )


async def amain(args: argparse.Namespace) -> int:
    settings = get_settings()
    pool = await asyncpg.create_pool(
        dsn_for_asyncpg(settings.database_url),
        min_size=1,
        max_size=4,
        timeout=3.0,
        init=init_connection,
    )
    db = cast(Db, pool)
    runtime = GraphRuntime(db_getter=lambda: db)

    selected = [
        case
        for case in CASES
        if (args.group is None or case.group == args.group)
        and (args.id is None or case.id == args.id)
    ]
    if args.limit is not None:
        selected = selected[: args.limit]

    results: list[CaseResult] = []
    try:
        for case in selected:
            item = await run_case(case, db=db, runtime=runtime)
            results.append(item)
            mark = "PASS" if item.ok else "FAIL"
            print(f"{mark} {item.id:<5} {item.route:<9} {item.latency_ms:>5}ms  {item.message}")
            for issue in item.issues:
                print(f"      - {issue}")
    finally:
        await pool.close()

    passed = sum(1 for item in results if item.ok)
    rate = passed / len(results) if results else 0.0
    REPORT_PATH.write_text(
        json.dumps(
            {"pass_rate": rate, "cases": [asdict(item) for item in results]},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(
        f"\n{passed}/{len(results)} 通过，通过率 {rate:.1%}"
        f"（阈值 {PASS_RATE:.0%}），报告：{REPORT_PATH}"
    )
    return 0 if rate >= PASS_RATE else 1


def main() -> None:
    parser = argparse.ArgumentParser(description="eval harness")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--group", default=None)
    parser.add_argument("--id", dest="id", default=None)
    raise SystemExit(asyncio.run(amain(parser.parse_args())))


if __name__ == "__main__":
    main()
