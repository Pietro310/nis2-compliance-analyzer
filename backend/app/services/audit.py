"""Audit trail writer. Callers commit the session (event and change are atomic)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import request_id_var
from app.models.audit import AuditEvent
from app.models.enums import AuditEventType


def record_event(
    session: Session,
    event_type: AuditEventType,
    *,
    entity_type: str,
    entity_id: str,
    details: dict[str, Any] | None = None,
    actor: str = "local-user",
) -> AuditEvent:
    rid = request_id_var.get()
    event = AuditEvent(
        event_type=event_type.value,
        entity_type=entity_type,
        entity_id=entity_id,
        actor=actor,
        request_id=None if rid == "-" else rid,
        details=details or {},
    )
    session.add(event)
    return event


def list_events(
    session: Session, *, entity_ids: list[str] | None = None, limit: int = 100
) -> list[AuditEvent]:
    stmt = select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit)
    if entity_ids:
        stmt = stmt.where(AuditEvent.entity_id.in_(entity_ids))
    return list(session.scalars(stmt))
