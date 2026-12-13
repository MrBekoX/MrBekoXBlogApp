"""Shared request/token windows and the masked audit chain.

Revision ID: 0010
Revises: 0009
"""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE agent.readiness_counters (
            scope_key text NOT NULL CHECK (length(scope_key) BETWEEN 1 AND 256),
            bucket_start timestamptz NOT NULL,
            requests bigint NOT NULL DEFAULT 0 CHECK (requests >= 0),
            tokens bigint NOT NULL DEFAULT 0 CHECK (tokens >= 0),
            PRIMARY KEY (scope_key, bucket_start)
        )
    """)
    op.execute("""
        CREATE TABLE agent.readiness_audit (
            sequence bigserial PRIMARY KEY,
            recorded_at timestamptz NOT NULL DEFAULT now(),
            expires_at timestamptz NOT NULL,
            prev_hash text NOT NULL CHECK (length(prev_hash) = 64),
            record_hash text NOT NULL CHECK (length(record_hash) = 64),
            body jsonb NOT NULL
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE agent.readiness_audit")
    op.execute("DROP TABLE agent.readiness_counters")
