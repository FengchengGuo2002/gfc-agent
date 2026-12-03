"""订单演示数据与核验审计。

Revision ID: 0003_orders
Revises: 0002_knowledge
Create Date: 2026-12-02

- mock_order：P5 的订单数据源（种子表，不参与业务外键）
- identity_verification：每次核验尝试都落一行，用于「失败计数 + 锁定」与审计
  （Redis 未接入期间，失败计数直接查这张表）
"""

from __future__ import annotations

from alembic import op

revision = "0003_orders"
down_revision = "0002_knowledge"
branch_labels = None
depends_on = None

_UPGRADE: list[str] = [
    """
    CREATE TABLE mock_order (
        order_no       text PRIMARY KEY,
        phone_hash     text NOT NULL,
        status         text NOT NULL DEFAULT 'paid',
        amount_cents   int  NOT NULL DEFAULT 0,
        address_masked text,
        carrier        text,
        tracking_no    text,
        created_at     timestamptz NOT NULL DEFAULT now(),
        shipped_at     timestamptz,
        delivered_at   timestamptz,
        updated_at     timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX mock_order_phone_hash_idx ON mock_order (phone_hash)",
    """
    CREATE TABLE identity_verification (
        id         bigserial PRIMARY KEY,
        session_id uuid NOT NULL REFERENCES session(id) ON DELETE CASCADE,
        order_no   text,
        phone_hash text,
        result     text NOT NULL CHECK (result IN ('ok', 'fail')),
        ip         text,
        created_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX identity_verification_session_idx "
    "ON identity_verification (session_id, created_at DESC)",
    "CREATE INDEX identity_verification_order_idx "
    "ON identity_verification (order_no, created_at DESC)",
]

_DOWNGRADE: list[str] = [
    "DROP TABLE IF EXISTS identity_verification",
    "DROP TABLE IF EXISTS mock_order",
]


def upgrade() -> None:
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in _DOWNGRADE:
        op.execute(statement)
