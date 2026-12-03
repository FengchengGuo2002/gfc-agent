"""初始化：session / message / message_event

Revision ID: 0001_init
Revises:
Create Date: 2026-11-28

只建 P2 事件通道需要的三张表。identity_verification / handoff / ticket /
mock_order / knowledge_* / audit_log / eval_case 在各自的里程碑里加新迁移。
"""

from __future__ import annotations

from alembic import op

revision = "0001_init"
down_revision = None
branch_labels = None
depends_on = None

_UPGRADE: list[str] = [
    """
    CREATE TABLE session (
        id                uuid PRIMARY KEY,
        tenant_id         text NOT NULL DEFAULT 'default',
        channel           text NOT NULL,
        user_ref          text,
        status            text NOT NULL DEFAULT 'active',
        last_seq          bigint NOT NULL DEFAULT 0,
        verified_order_no text,
        verified_until    timestamptz,
        summary           text,
        satisfaction      smallint,
        meta              jsonb NOT NULL DEFAULT '{}',
        created_at        timestamptz NOT NULL DEFAULT now(),
        updated_at        timestamptz NOT NULL DEFAULT now(),
        closed_at         timestamptz
    )
    """,
    """
    CREATE TABLE message (
        id            uuid PRIMARY KEY,
        session_id    uuid NOT NULL REFERENCES session(id) ON DELETE CASCADE,
        seq           bigint NOT NULL,
        role          text NOT NULL,
        content       text NOT NULL,
        client_msg_id uuid,
        status        text NOT NULL DEFAULT 'done',
        intent        text,
        citations     jsonb NOT NULL DEFAULT '[]',
        usage         jsonb NOT NULL DEFAULT '{}',
        latency_ms    int,
        error_code    text,
        created_at    timestamptz NOT NULL DEFAULT now(),
        UNIQUE (session_id, seq),
        UNIQUE (session_id, client_msg_id)
    )
    """,
    "CREATE INDEX message_session_created_idx ON message (session_id, created_at DESC)",
    """
    CREATE TABLE message_event (
        id         bigserial PRIMARY KEY,
        session_id uuid NOT NULL REFERENCES session(id) ON DELETE CASCADE,
        message_id uuid NOT NULL REFERENCES message(id) ON DELETE CASCADE,
        event_type text NOT NULL,
        payload    jsonb NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX message_event_session_id_idx ON message_event (session_id, id)",
    "CREATE INDEX message_event_message_id_idx ON message_event (message_id, id)",
    "CREATE INDEX message_event_created_at_idx ON message_event (created_at)",
]

_DOWNGRADE: list[str] = [
    "DROP TABLE message_event",
    "DROP TABLE message",
    "DROP TABLE session",
]


def upgrade() -> None:
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in _DOWNGRADE:
        op.execute(statement)
