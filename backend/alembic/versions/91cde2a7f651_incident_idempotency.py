"""add idempotency key to simulated incident creation"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "91cde2a7f651"
down_revision: str | None = "44dc82659217"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("incidents", sa.Column("idempotency_key", sa.String(length=100)))
    op.create_index("uq_incident_idempotency", "incidents", ["idempotency_key"], unique=True)


def downgrade() -> None:
    op.drop_index("uq_incident_idempotency", table_name="incidents")
    op.drop_column("incidents", "idempotency_key")
