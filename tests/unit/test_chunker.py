"""切片与解析的单元测试：不连库、不连网。"""

from __future__ import annotations

from gfc_agent.rag.chunker import chunk_document, chunk_section
from gfc_agent.rag.parsers import Section, parse_markdown

SAMPLE = """# 售后政策

## 七天无理由退货

自签收之日起 7 天内，商品未使用、吊牌完好、包装完整，可以申请无理由退货。
以下商品不支持无理由退货：贴身衣物、定制商品、已拆封的食品。

## 退款到账时间

退款审核通过后原路退回：微信 1–3 个工作日，银行卡 3–7 个工作日。
"""


def test_parse_splits_by_heading() -> None:
    sections = parse_markdown(SAMPLE)
    assert [s.heading for s in sections] == ["七天无理由退货", "退款到账时间"]
    assert all(s.title == "售后政策" for s in sections)


def test_chunk_prefix_contains_title_and_heading() -> None:
    sections = parse_markdown(SAMPLE)
    chunks = chunk_document(sections, max_chars=700, min_chars=50, overlap=20)
    assert chunks
    assert chunks[0].text.startswith("【售后政策 > 七天无理由退货】")


def test_chunk_respects_max_chars() -> None:
    long_text = "这是一句测试文本。" * 200
    section = Section(title="标题", heading="小节", text=long_text)
    chunks = chunk_section(section, max_chars=300, min_chars=50, overlap=30)
    assert len(chunks) > 1
    assert all(len(chunk.text) <= 320 for chunk in chunks)  # 300 + 前缀余量


def test_chunk_merges_short_tail() -> None:
    section = Section(title="标题", heading="", text="第一段。" * 60 + "尾。")
    chunks = chunk_section(section, max_chars=700, min_chars=200, overlap=0)
    assert len(chunks) == 1


def test_code_block_is_atomic() -> None:
    code = "```python\n" + "\n".join(f"line_{i} = {i}" for i in range(60)) + "\n```"
    section = Section(title="标题", heading="示例", text="说明文字。\n\n" + code)
    chunks = chunk_section(section, max_chars=200, min_chars=50, overlap=0)
    assert any("line_59" in chunk.text for chunk in chunks)


def test_empty_document_returns_no_chunk() -> None:
    assert parse_markdown("   \n\n") == []
