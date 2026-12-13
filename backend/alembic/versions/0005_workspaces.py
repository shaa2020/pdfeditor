"""Add customer workspaces and scope existing data to the original workspace.

Revision ID: 0005
Revises: 0004
"""

import uuid
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0005"
down_revision: Union[str, None] = "0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TENANT_TABLES = (
    "users", "companies", "documents", "document_versions", "detected_fields", "editing_jobs",
    "editing_job_items", "editing_rules", "rule_templates", "app_settings", "audit_logs",
)


def upgrade() -> None:
    default_workspace_id = uuid.uuid4()
    op.create_table(
        "workspaces",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.execute(sa.text(
        "INSERT INTO workspaces (id, name, created_at) VALUES (:id, :name, CURRENT_TIMESTAMP)"
    ).bindparams(id=default_workspace_id, name="Existing workspace"))

    for table in TENANT_TABLES:
        op.add_column(table, sa.Column("workspace_id", sa.Uuid(), nullable=True))
        if table == "users":
            op.execute(sa.text("UPDATE users SET workspace_id = :workspace_id").bindparams(
                workspace_id=default_workspace_id))
        else:
            op.execute(sa.text(f'UPDATE "{table}" SET workspace_id = :workspace_id').bindparams(
                workspace_id=default_workspace_id))
        op.alter_column(table, "workspace_id", nullable=False)
        op.create_foreign_key(f"fk_{table}_workspace_id", table, "workspaces", ["workspace_id"], ["id"],
                              ondelete="CASCADE")
        op.create_index(f"ix_{table}_workspace_id", table, ["workspace_id"])

    op.drop_constraint("app_settings_pkey", "app_settings", type_="primary")
    op.create_primary_key("pk_app_settings_workspace_key", "app_settings", ["workspace_id", "key"])

    # Keep workspace removal available through the existing workspace model.
    op.execute(sa.text("ALTER TABLE workspaces ENABLE ROW LEVEL SECURITY"))


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE workspaces DISABLE ROW LEVEL SECURITY"))
    op.drop_constraint("pk_app_settings_workspace_key", "app_settings", type_="primary")
    op.create_primary_key("app_settings_pkey", "app_settings", ["key"])
    for table in reversed(TENANT_TABLES):
        op.drop_index(f"ix_{table}_workspace_id", table_name=table)
        op.drop_constraint(f"fk_{table}_workspace_id", table, type_="foreignkey")
        op.drop_column(table, "workspace_id")
    op.drop_table("workspaces")
