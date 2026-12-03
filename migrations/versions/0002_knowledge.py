"""知识库：knowledge_doc / knowledge_chunk

Revision ID: 0002_knowledge
Revises: 0001_init
Create Date: 2026-12-01

embedding 固定 vector(1024)，与 GFC_EMBEDDING_DIM 一致（config 里有校验）。
检索走两路索引：HNSW（向量） + GIN（全文，降级用）。
"""

from __future__ import annotations

from alembic import op

revision = "0002_knowledge"
down_revision = "0001_init"
branch_labels = None
depends_on = None

_UPGRADE: list[str] = [
    "CREATE EXTENSION IF NOT EXISTS vector",
    """
    CREATE TABLE knowledge_doc (
        id           uuid PRIMARY KEY,
        source       text NOT NULL,
        title        text NOT NULL,
        content_hash text NOT NULL,
        version      int NOT NULL DEFAULT 1,
        status       text NOT NULL DEFAULT 'indexed',
        char_count   int NOT NULL DEFAULT 0,
        chunk_count  int NOT NULL DEFAULT 0,
        meta         jsonb NOT NULL DEFAULT '{}',
        created_at   timestamptz NOT NULL DEFAULT now(),
        updated_at   timestamptz NOT NULL DEFAULT now(),
        UNIQUE (source)
    )
    """,
    "CREATE INDEX knowledge_doc_content_hash_idx ON knowledge_doc (content_hash)",
    """
    CREATE TABLE knowledge_chunk (
        id          bigserial PRIMARY KEY,
        doc_id      uuid NOT NULL REFERENCES knowledge_doc(id) ON DELETE CASCADE,
        chunk_index int NOT NULL,
        heading     text,
        content     text NOT NULL,
        char_count  int NOT NULL DEFAULT 0,
        embedding   vector(1024) NOT NULL,
        created_at  timestamptz NOT NULL DEFAULT now(),
        UNIQUE (doc_id, chunk_index)
    )
    """,
    "CREATE INDEX knowledge_chunk_doc_idx ON knowledge_chunk (doc_id, chunk_index)",
    "CREATE INDEX knowledge_chunk_embedding_idx ON knowledge_chunk "
    "USING hnsw (embedding vector_cosine_ops)",
    "CREATE INDEX knowledge_chunk_tsv_idx ON knowledge_chunk "
    "USING gin (to_tsvector('simple', content))",
]

_DOWNGRADE: list[str] = [
    "DROP TABLE knowledge_chunk",
    "DROP TABLE knowledge_doc",
]


def upgrade() -> None:
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in _DOWNGRADE:
        op.execute(statement)
