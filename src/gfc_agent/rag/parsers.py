"""Markdown 解析：把一篇文档拆成带标题层级的段落。

输出 Section 的 heading 会拼进切片前缀【title > heading】，
既给模型上下文，也保证同一段文字在不同标题下向量不同。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_HEADING = re.compile(r"^(#{1,3})\s+(.+?)\s*$", re.MULTILINE)


@dataclass(frozen=True, slots=True)
class Section:
    """一个标题下的一段正文。heading 为空表示文档级内容（h1 前言或无标题文档）。"""

    title: str
    heading: str
    text: str


def parse_markdown(text: str, *, title: str | None = None) -> list[Section]:
    """按 h1–h3 切分；h1 作为文档标题，正文段落挂在最近的标题下。"""
    doc_title = (title or "").strip()
    body = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not body:
        return []

    matches = list(_HEADING.finditer(body))
    if not matches:
        return [Section(title=doc_title or "（无标题）", heading="", text=body)]

    sections: list[Section] = []
    preamble = body[: matches[0].start()].strip()
    if preamble:
        sections.append(Section(title=doc_title or "（无标题）", heading="", text=preamble))

    for index, match in enumerate(matches):
        level = len(match.group(1))
        heading = match.group(2).strip()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(body)
        content = body[match.end() : end].strip()
        if level == 1 and not doc_title:
            doc_title = heading
        if content:
            sections.append(
                Section(
                    title=doc_title or heading,
                    heading="" if level == 1 else heading,
                    text=content,
                )
            )
    return sections
