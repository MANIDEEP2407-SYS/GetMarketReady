"""page measurements and feature assessments (Product agent)"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

JSON = postgresql.JSONB(astext_type=sa.Text())


def _owned(table: str) -> list:
    return [
        sa.ForeignKeyConstraint(
            ["audit_id", "workspace_id"],
            ["audits.id", "audits.workspace_id"],
            name=f"fk_{table}_audit",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["evidence_id", "audit_id"],
            ["evidence.id", "evidence.audit_id"],
            name=f"fk_{table}_evidence",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["agent_run_id"],
            ["agent_runs.id"],
            name=op.f(f"fk_{table}_agent_run_id_agent_runs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}")),
    ]


def upgrade() -> None:
    op.create_table(
        "page_measurements",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("audit_id", sa.Uuid(), nullable=False),
        sa.Column("agent_run_id", sa.Uuid(), nullable=False),
        sa.Column("url", sa.String(length=2000), nullable=False),
        sa.Column("final_url", sa.String(length=2000), nullable=True),
        sa.Column("host", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("desktop", JSON, nullable=False),
        sa.Column("mobile", JSON, nullable=False),
        sa.Column("violations", JSON, nullable=False),
        sa.Column("blocked_hosts", JSON, nullable=False),
        sa.Column("evidence_id", sa.Uuid(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "status in ('measured','blocked')", name=op.f("ck_page_measurements_status_valid")
        ),
        sa.CheckConstraint(
            "status <> 'measured' or evidence_id is not null",
            name=op.f("ck_page_measurements_measurement_has_evidence"),
        ),
        *_owned("page_measurements"),
    )
    op.create_index("ix_page_measurements_audit_id", "page_measurements", ["audit_id"])

    op.create_table(
        "feature_assessments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("audit_id", sa.Uuid(), nullable=False),
        sa.Column("agent_run_id", sa.Uuid(), nullable=False),
        sa.Column("requirement_id", sa.Uuid(), nullable=True),
        sa.Column("feature", sa.Text(), nullable=False),
        sa.Column("classification", sa.String(length=16), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("certainty", sa.Float(), nullable=False),
        sa.Column("needs_user_confirmation", sa.Boolean(), nullable=False),
        sa.Column("question", sa.Text(), nullable=True),
        sa.Column("evidence_id", sa.Uuid(), nullable=False),
        sa.Column("decision", sa.String(length=16), nullable=True),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "classification in ('essential','valuable','optional','redundant','unnecessary',"
            "'harmful')",
            name=op.f("ck_feature_assessments_classification_valid"),
        ),
        sa.CheckConstraint(
            "certainty >= 0 and certainty <= 1", name=op.f("ck_feature_assessments_certainty_range")
        ),
        sa.CheckConstraint(
            "classification not in ('redundant','unnecessary','harmful') or certainty >= 0.8 "
            "or needs_user_confirmation",
            name=op.f("ck_feature_assessments_uncertain_negative_asks"),
        ),
        sa.CheckConstraint(
            "decision is null or decision in ('keep','remove','unsure')",
            name=op.f("ck_feature_assessments_decision_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"],
            ["users.id"],
            name=op.f("fk_feature_assessments_decided_by_users"),
            ondelete="SET NULL",
        ),
        *_owned("feature_assessments"),
    )
    op.create_index("ix_feature_assessments_audit_id", "feature_assessments", ["audit_id"])


def downgrade() -> None:
    op.drop_index("ix_feature_assessments_audit_id", table_name="feature_assessments")
    op.drop_table("feature_assessments")
    op.drop_index("ix_page_measurements_audit_id", table_name="page_measurements")
    op.drop_table("page_measurements")
