"""builder projects and checkpoints"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "builder_projects",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("plan", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("plan_approved_by", sa.Uuid(), nullable=True),
        sa.Column("plan_approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pending", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("budget_usd", sa.Numeric(precision=10, scale=4), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "state in ('planning', 'plan_ready', 'generating', 'ready', 'changing', 'failed')",
            name=op.f("ck_builder_projects_state_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["applications.id"],
            name=op.f("fk_builder_projects_application_id_applications"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_builder_projects_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["plan_approved_by"],
            ["users.id"],
            name=op.f("fk_builder_projects_plan_approved_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_builder_projects_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_builder_projects")),
        sa.UniqueConstraint("id", "workspace_id", name="uq_builder_projects_id_workspace_id"),
    )
    op.create_index(
        op.f("ix_builder_projects_workspace_id"), "builder_projects", ["workspace_id"], unique=False
    )
    op.create_table(
        "builder_checkpoints",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("parent_id", sa.Uuid(), nullable=True),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("request", sa.Text(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("files", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("storage_key", sa.String(length=255), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind in ('generated','change','restored')",
            name=op.f("ck_builder_checkpoints_kind_valid"),
        ),
        sa.CheckConstraint(
            "(number = 1) = (parent_id is null)",
            name=op.f("ck_builder_checkpoints_parent_unless_first"),
        ),
        sa.CheckConstraint("number >= 1", name=op.f("ck_builder_checkpoints_number_positive")),
        sa.ForeignKeyConstraint(
            ["parent_id"],
            ["builder_checkpoints.id"],
            name=op.f("fk_builder_checkpoints_parent_id_builder_checkpoints"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "workspace_id"],
            ["builder_projects.id", "builder_projects.workspace_id"],
            name="fk_builder_checkpoints_project",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"],
            ["users.id"],
            name=op.f("fk_builder_checkpoints_requested_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_builder_checkpoints")),
        sa.UniqueConstraint("project_id", "number", name="uq_builder_checkpoints_project_number"),
    )
    op.create_index(
        "ix_builder_checkpoints_project_id", "builder_checkpoints", ["project_id"], unique=False
    )
    op.add_column("model_calls", sa.Column("builder_project_id", sa.Uuid(), nullable=True))
    op.alter_column("model_calls", "audit_id", existing_type=sa.UUID(), nullable=True)
    op.create_index(
        "ix_model_calls_builder_project_id", "model_calls", ["builder_project_id"], unique=False
    )
    op.create_foreign_key(
        "fk_model_calls_builder_project",
        "model_calls",
        "builder_projects",
        ["builder_project_id", "workspace_id"],
        ["id", "workspace_id"],
        ondelete="CASCADE",
    )
    op.create_check_constraint(
        op.f("ck_model_calls_one_owner"),
        "model_calls",
        "num_nonnulls(audit_id, builder_project_id) = 1",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_model_calls_one_owner"), "model_calls", type_="check")
    op.drop_constraint("fk_model_calls_builder_project", "model_calls", type_="foreignkey")
    op.drop_index("ix_model_calls_builder_project_id", table_name="model_calls")
    op.alter_column("model_calls", "audit_id", existing_type=sa.UUID(), nullable=False)
    op.drop_column("model_calls", "builder_project_id")
    op.drop_index("ix_builder_checkpoints_project_id", table_name="builder_checkpoints")
    op.drop_table("builder_checkpoints")
    op.drop_index(op.f("ix_builder_projects_workspace_id"), table_name="builder_projects")
    op.drop_table("builder_projects")
