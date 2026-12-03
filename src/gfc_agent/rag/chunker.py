"""切片：按段落装箱、按句子边界断开；代码块与表格保持不可分。

三条硬规则（对应设计文档 §7.4）：
1. 单块不超过 max_chars，短于 min_chars 的尾块向前合并；
2. 相邻块保留 overlap 个字符的重叠，避免语义被切断；
3. 代码块 / 表格整块保留，宁可超长也不截断。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from gfc_agent.rag.parsers import Section

_SENTENCE_END = "。！？；!?;"
_BLANK_LINE = re.compile(r"\n\s*\n")


@dataclass(frozen=True, slots=True)
class Chunk:
    """切片结果：text 已带【title > heading】前缀。"""

    text: str
    heading: str


def chunk_section(
    section: Section,
    *,
    max_chars: int = 700,
    min_chars: int = 200,
    overlap: int = 80,
) -> list[Chunk]:
    units = _split_units(section.text, max_chars=max_chars)
    if not units:
        return []

    pieces: list[str] = []
    buffer = ""
    for unit in units:
        if not buffer:
            buffer = unit
        elif len(buffer) + 1 + len(unit) <= max_chars:
            buffer = f"{buffer}\n{unit}"
        else:
            pieces.append(buffer)
            tail = buffer[-overlap:] if overlap > 0 else ""
            buffer = f"{tail}\n{unit}" if tail else unit
    if buffer:
        pieces.append(buffer)

    return [
        Chunk(text=_prefix(section, piece), heading=section.heading)
        for piece in _merge_short(pieces, max_chars=max_chars, min_chars=min_chars)
    ]


def chunk_document(
    sections: Sequence[Section],
    *,
    max_chars: int = 700,
    min_chars: int = 200,
    overlap: int = 80,
) -> list[Chunk]:
    chunks: list[Chunk] = []
    for section in sections:
        chunks.extend(
            chunk_section(
                section,
                max_chars=max_chars,
                min_chars=min_chars,
                overlap=overlap,
            )
        )
    return chunks


def _prefix(section: Section, text: str) -> str:
    if section.heading:
        return f"【{section.title} > {section.heading}】{text}"
    return f"【{section.title}】{text}"


def _split_units(text: str, *, max_chars: int) -> list[str]:
    """先按空行分块，代码块/表格整块保留，其余再切句。"""
    units: list[str] = []
    for block in _BLANK_LINE.split(text):
        block = block.strip()
        if not block:
            continue
        if block.startswith("```") or _is_table(block):
            units.append(block)
            continue
        units.extend(_split_sentences(block, max_chars=max_chars))
    return units


def _is_table(block: str) -> bool:
    lines = [line.strip() for line in block.splitlines() if line.strip()]
    return bool(lines) and all(line.startswith("|") for line in lines)


def _split_sentences(block: str, *, max_chars: int) -> list[str]:
    sentences: list[str] = []
    current = ""
    for ch in block:
        current += ch
        if ch in _SENTENCE_END:
            sentences.append(current.strip())
            current = ""
    if current.strip():
        sentences.append(current.strip())

    units: list[str] = []
    for sentence in sentences:
        if len(sentence) <= max_chars:
            units.append(sentence)
            continue
        for start in range(0, len(sentence), max_chars):
            units.append(sentence[start : start + max_chars])
    return units


def _merge_short(pieces: list[str], *, max_chars: int, min_chars: int) -> list[str]:
    """尾块太短就并回前一块，避免出现「几字一块」的噪声。"""
    merged: list[str] = []
    for piece in pieces:
        if merged and len(piece) < min_chars and len(merged[-1]) + 1 + len(piece) <= max_chars:
            merged[-1] = f"{merged[-1]}\n{piece}"
        else:
            merged.append(piece)
    return merged
