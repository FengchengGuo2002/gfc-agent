"""配置项校验测试。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from gfc_agent.config import Settings, get_settings


def test_settings_is_cached() -> None:
    assert get_settings() is get_settings()


def test_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GFC_MAX_TURNS", "3")
    get_settings.cache_clear()
    assert get_settings().max_turns == 3


def test_reject_non_asyncpg_url() -> None:
    with pytest.raises(ValidationError):
        Settings(database_url="mysql://localhost/gfc")


def test_reject_min_score_out_of_range() -> None:
    with pytest.raises(ValidationError):
        Settings(retrieval_min_score=1.5)


def test_reject_bad_chunk_params() -> None:
    with pytest.raises(ValidationError):
        Settings(chunk_max_chars=100, chunk_min_chars=200)
