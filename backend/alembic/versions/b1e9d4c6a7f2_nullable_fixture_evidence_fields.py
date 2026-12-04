"""allow simulator fixtures to retain unknown evidence fields as NULL"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b1e9d4c6a7f2"
down_revision: str | None = "6d090b4c13a2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("alerts") as batch_op:
        batch_op.alter_column(
            "severity",
            existing_type=sa.String(length=12),
            nullable=True,
        )
        batch_op.alter_column(
            "status",
            existing_type=sa.String(length=12),
            nullable=True,
        )
    metric_columns = (
        ("error_rate", sa.Float()),
        ("p95_latency_ms", sa.Integer()),
        ("db_connections", sa.Integer()),
        ("db_connection_limit", sa.Integer()),
        ("memory_pct", sa.Float()),
        ("auth_failures_per_minute", sa.Integer()),
        ("suspicious_accesses", sa.Integer()),
        ("rate_limit_events_per_minute", sa.Integer()),
    )
    with op.batch_alter_table("metric_snapshots") as batch_op:
        for name, column_type in metric_columns:
            batch_op.alter_column(name, existing_type=column_type, nullable=True)


def downgrade() -> None:
    connection = op.get_bind()
    unknown_values = connection.execute(
        sa.text("SELECT COUNT(*) FROM alerts WHERE severity IS NULL OR status IS NULL")
    ).scalar_one()
    unknown_metrics = connection.execute(
        sa.text(
            "SELECT COUNT(*) FROM metric_snapshots WHERE "
            "error_rate IS NULL OR p95_latency_ms IS NULL OR db_connections IS NULL OR "
            "db_connection_limit IS NULL OR memory_pct IS NULL OR "
            "auth_failures_per_minute IS NULL OR suspicious_accesses IS NULL OR "
            "rate_limit_events_per_minute IS NULL"
        )
    ).scalar_one()
    if unknown_values or unknown_metrics:
        raise RuntimeError(
            "cannot downgrade nullability while unknown fixture evidence fields exist"
        )
    with op.batch_alter_table("alerts") as batch_op:
        batch_op.alter_column(
            "severity",
            existing_type=sa.String(length=12),
            nullable=False,
        )
    metric_columns = (
        ("error_rate", sa.Float()),
        ("p95_latency_ms", sa.Integer()),
        ("db_connections", sa.Integer()),
        ("db_connection_limit", sa.Integer()),
        ("memory_pct", sa.Float()),
        ("auth_failures_per_minute", sa.Integer()),
        ("suspicious_accesses", sa.Integer()),
        ("rate_limit_events_per_minute", sa.Integer()),
    )
    with op.batch_alter_table("metric_snapshots") as batch_op:
        for name, column_type in metric_columns:
            batch_op.alter_column(name, existing_type=column_type, nullable=False)
        batch_op.alter_column(
            "status",
            existing_type=sa.String(length=12),
            nullable=False,
        )
