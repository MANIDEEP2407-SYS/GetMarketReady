"""improvement cycles and their findings"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Lets improvement_findings require that a chosen finding belongs to the baseline audit.
    op.create_unique_constraint("uq_findings_id_audit_id", "findings", ["id", "audit_id"])
    op.create_table(
        "improvement_cycles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("baseline_audit_id", sa.Uuid(), nullable=False),
        sa.Column("followup_audit_id", sa.Uuid(), nullable=True),
        sa.Column("builder_project_id", sa.Uuid(), nullable=True),
        sa.Column("fix_request", sa.Text(), nullable=True),
        sa.Column("fix_from_version", sa.Integer(), nullable=True),
        sa.Column("fix_requested_by", sa.Uuid(), nullable=True),
        sa.Column("fix_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("changes", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(state = 'complete') = (completed_at is not null)",
            name=op.f("ck_improvement_cycles_completed_when_complete"),
        ),
        sa.CheckConstraint(
            "state in ('open', 'complete', 'cancelled')",
            name=op.f("ck_improvement_cycles_state_valid"),
        ),
        sa.CheckConstraint(
            "followup_audit_id <> baseline_audit_id",
            name=op.f("ck_improvement_cycles_followup_differs"),
        ),
        sa.CheckConstraint("number >= 1", name=op.f("ck_improvement_cycles_number_positive")),
        sa.ForeignKeyConstraint(
            ["application_id", "workspace_id"],
            ["applications.id", "applications.workspace_id"],
            name="fk_improvement_cycles_application",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["baseline_audit_id", "workspace_id"],
            ["audits.id", "audits.workspace_id"],
            name="fk_improvement_cycles_baseline",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["builder_project_id"],
            ["builder_projects.id"],
            name=op.f("fk_improvement_cycles_builder_project_id_builder_projects"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_improvement_cycles_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["fix_requested_by"],
            ["users.id"],
            name=op.f("fk_improvement_cycles_fix_requested_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["followup_audit_id", "workspace_id"],
            ["audits.id", "audits.workspace_id"],
            name="fk_improvement_cycles_followup",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_improvement_cycles")),
        sa.UniqueConstraint("application_id", "number", name="uq_improvement_cycles_number"),
        sa.UniqueConstraint(
            "id", "baseline_audit_id", name="uq_improvement_cycles_id_baseline_audit_id"
        ),
        sa.UniqueConstraint("id", "workspace_id", name="uq_improvement_cycles_id_workspace_id"),
    )
    op.create_index(
        "uq_improvement_cycles_one_open",
        "improvement_cycles",
        ["application_id"],
        unique=True,
        postgresql_where=sa.text("state = 'open'"),
    )
    op.create_table(
        "improvement_findings",
        sa.Column("cycle_id", sa.Uuid(), nullable=False),
        sa.Column("finding_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("baseline_audit_id", sa.Uuid(), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("followup_finding_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("evidence_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("basis", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "outcome in ('resolved', 'not_resolved', 'regressed', 'not_checked')",
            name=op.f("ck_improvement_findings_outcome_valid"),
        ),
        sa.CheckConstraint(
            "(outcome is null) = (decided_at is null)",
            name=op.f("ck_improvement_findings_decided_with_outcome"),
        ),
        sa.CheckConstraint(
            "outcome is null or note is not null",
            name=op.f("ck_improvement_findings_outcome_explained"),
        ),
        sa.ForeignKeyConstraint(
            ["cycle_id", "baseline_audit_id"],
            ["improvement_cycles.id", "improvement_cycles.baseline_audit_id"],
            name="fk_improvement_findings_baseline",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["cycle_id", "workspace_id"],
            ["improvement_cycles.id", "improvement_cycles.workspace_id"],
            name="fk_improvement_findings_cycle",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["finding_id", "baseline_audit_id"],
            ["findings.id", "findings.audit_id"],
            name="fk_improvement_findings_finding",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("cycle_id", "finding_id", name=op.f("pk_improvement_findings")),
    )


def downgrade() -> None:
    op.drop_constraint("uq_findings_id_audit_id", "findings", type_="unique")
    op.drop_table("improvement_findings")
    op.drop_index(
        "uq_improvement_cycles_one_open",
        table_name="improvement_cycles",
        postgresql_where=sa.text("state = 'open'"),
    )
    op.drop_table("improvement_cycles")
