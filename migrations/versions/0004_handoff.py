"""P6-1：转人工队列、工单、审计日志。

revision = "0004_handoff"
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004_handoff"
down_revision = "0003_orders"
branch_labels = None
depends_on = None

_UPGRADE = [
    """
    CREATE TABLE handoff (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        session_id uuid NOT NULL REFERENCES session(id) ON DELETE CASCADE,
        reason text NOT NULL,
        priority int NOT NULL DEFAULT 2,
        status text NOT NULL DEFAULT 'queued'
            CHECK (status IN ('queued', 'accepted', 'resolved', 'timeout')),
        assignee text,
        summary text,
        created_at timestamptz NOT NULL DEFAULT now(),
        accepted_at timestamptz,
        resolved_at timestamptz
    )
    """,
    "CREATE INDEX handoff_queue_idx ON handoff (status, priority, created_at)",
    """
    CREATE UNIQUE INDEX handoff_active_session_idx
        ON handoff (session_id) WHERE status IN ('queued', 'accepted')
    """,
    """
    CREATE TABLE ticket (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        ticket_no text NOT NULL UNIQUE,
        session_id uuid NOT NULL REFERENCES session(id) ON DELETE CASCADE,
        handoff_id uuid NOT NULL UNIQUE REFERENCES handoff(id) ON DELETE CASCADE,
        title text NOT NULL,
        status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX ticket_status_idx ON ticket (status, created_at)",
    """
    CREATE TABLE audit_log (
        id bigserial PRIMARY KEY,
        session_id uuid,
        actor text NOT NULL,
        action text NOT NULL,
        detail jsonb NOT NULL DEFAULT '{}'::jsonb,
        ip text,
        created_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX audit_log_session_idx ON audit_log (session_id, id)",
    "CREATE INDEX audit_log_action_idx ON audit_log (action, created_at)",
]

_DOWNGRADE = [
    "DROP TABLE IF EXISTS audit_log",
    "DROP TABLE IF EXISTS ticket",
    "DROP TABLE IF EXISTS handoff",
]


def upgrade() -> None:
    for stmt in _UPGRADE:
        op.execute(sa.text(stmt))


def downgrade() -> None:
    for stmt in _DOWNGRADE:
        op.execute(sa.text(stmt))
