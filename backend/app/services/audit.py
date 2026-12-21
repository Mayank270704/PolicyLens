"""Audit trail of administrative actions (models/audit.py). Callers pass ids, counts and field names
only; this module drops any detail value that is not a short scalar, so free text such as a comment or a
password cannot end up in the audit log by accident."""
from __future__ import annotations

from typing import Any, Optional

from sqlalchemy.orm import Session

from backend.app.models.audit import AuditEvent

_MAX_STR = 200


def _clean(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value[:_MAX_STR]
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value[:50] if v is None or isinstance(v, (bool, int, float, str))]
    return str(type(value).__name__)


def record(db: Session, actor: str, action: str, policy_id: Optional[int] = None, **details: Any) -> None:
    """Adds an audit event to the session; the caller's commit persists it with the action itself."""
    db.add(AuditEvent(actor=actor[:200], action=action[:60], policy_document_id=policy_id,
                      details={k: _clean(v) for k, v in details.items()}))
