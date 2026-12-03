"""Alembic 异步迁移环境。

schema 的唯一真相源是本目录 versions/ 下的 DDL，不使用 ORM 元数据，
因此 target_metadata 保持 None，也不提供 autogenerate。
连接串统一从应用配置 GFC_DATABASE_URL 读取，避免 alembic.ini 与 .env 两处维护。
"""

from __future__ import annotations

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from gfc_agent.config import get_settings

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# 必须以 sqlalchemy 方言前缀开头（postgresql+asyncpg://），config.py 已校验
config.set_main_option("sqlalchemy.url", get_settings().database_url)
target_metadata = None


def run_migrations_offline() -> None:
    """离线模式只生成 SQL，不连库。"""
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
