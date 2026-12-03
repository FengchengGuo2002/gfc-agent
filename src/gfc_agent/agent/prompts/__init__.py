"""Prompt 加载：同目录 .md 读取并缓存，改 prompt 需重启进程。"""

from __future__ import annotations

from functools import cache
from pathlib import Path

_DIR = Path(__file__).parent


@cache
def load(name: str) -> str:
    """按名字加载 prompt（不带 .md 后缀）。"""
    return (_DIR / f"{name}.md").read_text(encoding="utf-8").strip()
