"""Workspace scoping for every application-owned ORM row."""

from __future__ import annotations

import uuid

from sqlalchemy import event
from sqlalchemy.orm import Session, with_loader_criteria

from app.models.models import TenantScopedMixin


def set_workspace(db: Session, workspace_id: uuid.UUID) -> None:
    db.info["workspace_id"] = workspace_id


@event.listens_for(Session, "do_orm_execute")
def _scope_orm_reads(execute_state) -> None:
    workspace_id = execute_state.session.info.get("workspace_id")
    if not workspace_id or execute_state.execution_options.get("ignore_workspace_scope"):
        return
    if not (execute_state.is_select or execute_state.is_update or execute_state.is_delete):
        return
    execute_state.statement = execute_state.statement.options(
        with_loader_criteria(
            TenantScopedMixin,
            lambda row: row.workspace_id == workspace_id,
            include_aliases=True,
        )
    )


@event.listens_for(Session, "before_flush")
def _assign_workspace(session: Session, _flush_context, _instances) -> None:
    workspace_id = session.info.get("workspace_id")
    for row in session.new:
        if isinstance(row, TenantScopedMixin):
            if not workspace_id:
                if not row.workspace_id:
                    raise RuntimeError("A workspace must be selected before creating customer data.")
            elif row.workspace_id not in (None, workspace_id):
                raise RuntimeError("Customer data cannot be created for another workspace.")
            else:
                row.workspace_id = workspace_id
    for row in session.dirty:
        if isinstance(row, TenantScopedMixin) and workspace_id and row.workspace_id != workspace_id:
            raise RuntimeError("Customer data cannot be moved between workspaces.")
