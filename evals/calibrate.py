"""阈值标定：正/负例各打一遍分，输出建议的 GFC_RETRIEVAL_MIN_SCORE。"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
from datetime import UTC, datetime
from pathlib import Path

from gfc_agent.config import get_settings
from gfc_agent.rag import retriever
from gfc_agent.rag.embedding import get_embedder
from gfc_agent.storage.db import Database

# 12 条应能命中资料的问题（对应 knowledge/ 下的标题）
POSITIVES = [
    "多久发货",
    "偏远地区几天能到",
    "运费怎么算",
    "满多少包邮",
    "发票怎么开",
    "订单发货前能改地址吗",
    "客服几点上班",
    "七天无理由退货有什么条件",
    "退款多久能到账",
    "质量问题退换谁承担运费",
    "换货流程是什么",
    "怎么投诉客服",
]

# 8 条知识库不该命中的问题
NEGATIVES = [
    "今天天气怎么样",
    "帮我写一首诗",
    "推荐几只股票",
    "Python 怎么读文件",
    "明天北京会下雨吗",
    "你是谁",
    "谢谢",
    "1+1 等于几",
]


async def main(write: bool) -> None:
    settings = get_settings()
    # 标定时把绝对阈值置 0，先拿到原始分数分布
    probe = settings.model_copy(update={"retrieval_min_score": 0.0})
    db = Database(settings)
    await db.connect()
    embedder = get_embedder(settings)
    try:
        pos: list[dict[str, object]] = []
        for query in POSITIVES:
            result = await retriever.retrieve(db, embedder, query=query, settings=probe)
            top = result.hits[0] if result.hits else None
            pos.append(
                {
                    "query": query,
                    "heading": top.heading if top else None,
                    "score": round(top.score, 4) if top else 0.0,
                }
            )
        neg: list[dict[str, object]] = []
        for query in NEGATIVES:
            result = await retriever.retrieve(db, embedder, query=query, settings=probe)
            top = result.hits[0] if result.hits else None
            neg.append({"query": query, "score": round(top.score, 4) if top else 0.0})
    finally:
        await db.close()

    print(f"{'类型':<6}{'分数':>8}  查询")
    for item in pos:
        print(f"{'正例':<6}{item['score']:>8}  {item['query']}  → {item['heading']}")
    for item in neg:
        print(f"{'负例':<6}{item['score']:>8}  {item['query']}")

    pos_scores = [float(item["score"]) for item in pos]
    neg_scores = [float(item["score"]) for item in neg]
    pos_min, pos_mid, pos_max = min(pos_scores), statistics.median(pos_scores), max(pos_scores)
    neg_min, neg_mid, neg_max = min(neg_scores), statistics.median(neg_scores), max(neg_scores)
    print(f"\n正例：min={pos_min:.4f}  median={pos_mid:.4f}  max={pos_max:.4f}")
    print(f"负例：min={neg_min:.4f}  median={neg_mid:.4f}  max={neg_max:.4f}")

    # suggested = round(min(neg_scores) - 0.02, 2)
    # print(f"\n建议阈值（负例最低分 - 0.02）= {suggested}")
    # if suggested >= min(pos_scores):
    #     print("⚠️ 正负例不可分：知识库或语料太窄，需要扩语料而不是调阈值")
    neg_top = max(neg_scores)
    pos_bottom = min(pos_scores)
    gap = pos_bottom - neg_top
    suggested = round((neg_top + pos_bottom) / 2, 2)
    print(f"\n正例最低={pos_bottom:.4f}  负例最高={neg_top:.4f}  间隔={gap:.4f}")
    print(f"建议阈值（两类中点，向下取整到 0.60 这种整档）= {suggested}")
    if gap < 0.05:
        print("⚠️ 两类几乎重叠：扩语料或换 embedding 模型，不要硬调阈值")

    if write:
        target = Path("evals/thresholds.json")
        target.parent.mkdir(exist_ok=True)
        target.write_text(
            json.dumps(
                {
                    "generated_at": datetime.now(UTC).isoformat(),
                    "suggested_min_score": suggested,
                    "positives": pos,
                    "negatives": neg,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"已写入 {target}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    asyncio.run(main(parser.parse_args().write))
