"""add idempotency markers for authenticated simulator maintenance"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "6d090b4c13a2"
down_revision: str | None = "91cde2a7f651"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "simulator_maintenance_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("operation", sa.String(length=32), nullable=False),
        sa.Column("idempotency_key", sa.String(length=100), nullable=False),
        sa.Column("parameters", sa.JSON(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idempotency_key", name="uq_maintenance_idempotency"),
    )


def downgrade() -> None:
    op.drop_table("simulator_maintenance_events")
