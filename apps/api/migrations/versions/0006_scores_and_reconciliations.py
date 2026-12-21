"""audit scores and finding reconciliations (Chief agent)"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

ORDER = "ARRAY['refuted','disputed','hypothesis','verified']"


def upgrade() -> None:
    op.add_column(
        "audits", sa.Column("scores", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )
    op.create_table(
        "finding_reconciliations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("audit_id", sa.Uuid(), nullable=False),
        sa.Column("agent_run_id", sa.Uuid(), nullable=False),
        sa.Column("finding_id", sa.Uuid(), nullable=False),
        sa.Column("related_finding_id", sa.Uuid(), nullable=True),
        sa.Column("relation", sa.String(length=16), nullable=False),
        sa.Column("previous", sa.String(length=16), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("evidence_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint(
            "relation in ('corroborates','contradicts')",
            name=op.f("ck_finding_reconciliations_relation_valid"),
        ),
        sa.CheckConstraint(
            "outcome in ('verified','hypothesis','disputed','refuted')",
            name=op.f("ck_finding_reconciliations_outcome_valid"),
        ),
        sa.CheckConstraint(
            f"array_position({ORDER}, outcome) <= array_position({ORDER}, previous)",
            name=op.f("ck_finding_reconciliations_never_raises"),
        ),
        sa.ForeignKeyConstraint(
            ["audit_id", "workspace_id"],
            ["audits.id", "audits.workspace_id"],
            name="fk_finding_reconciliations_audit",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["agent_run_id"],
            ["agent_runs.id"],
            name=op.f("fk_finding_reconciliations_agent_run_id_agent_runs"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["finding_id"],
            ["findings.id"],
            name=op.f("fk_finding_reconciliations_finding_id_findings"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["related_finding_id"],
            ["findings.id"],
            name=op.f("fk_finding_reconciliations_related_finding_id_findings"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_finding_reconciliations")),
    )
    op.create_index(
        "ix_finding_reconciliations_audit_id", "finding_reconciliations", ["audit_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_finding_reconciliations_audit_id", table_name="finding_reconciliations")
    op.drop_table("finding_reconciliations")
    op.drop_column("audits", "scores")
