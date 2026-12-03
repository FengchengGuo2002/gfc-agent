"""结构化日志：dev 彩色可读，prod JSON。"""

from __future__ import annotations

import io
import logging
import sys

import structlog
from structlog.types import Processor

from gfc_agent.config import Settings


def _force_utf8_stdout() -> None:
    """Windows 控制台默认 GBK，中文日志会乱码甚至抛 UnicodeEncodeError。"""
    stdout = sys.stdout
    if isinstance(stdout, io.TextIOWrapper):
        stdout.reconfigure(encoding="utf-8", errors="replace")


def configure_logging(settings: Settings) -> None:
    _force_utf8_stdout()
    level = logging.getLevelName(settings.log_level.upper())
    if not isinstance(level, int):
        level = logging.INFO
    logging.basicConfig(format="%(message)s", stream=sys.stdout, level=level)

    renderer: Processor
    if settings.env == "dev":
        renderer = structlog.dev.ConsoleRenderer(colors=True)
    else:
        renderer = structlog.processors.JSONRenderer()
    # if settings.env == "dev":
    #     renderer = structlog.dev.ConsoleRenderer(colors=True)
    # else:
    #     renderer = structlog.processors.JSONRenderer()

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )
