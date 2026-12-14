"""Faoliyat lentasi: har bir yaratish/tahrirlash/o'chirish yoziladi."""
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import inspect
from sqlalchemy.orm import Session

from app.models import ActivityLog, User

SKIP = {"password_hash", "created_at", "updated_at", "token_version", "failed_attempts", "blocked_until"}


def _json(v: Any) -> Any:
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    return v


def snap(obj: Any, extra: dict | None = None) -> dict:
    """ORM obyektining ustunlari (JSON uchun xavfsiz)."""
    data = {c.key: _json(getattr(obj, c.key)) for c in inspect(obj).mapper.column_attrs if c.key not in SKIP}
    if extra:
        data.update({k: _json(v) for k, v in extra.items()})
    return data


def log(
    db: Session, user: User | None, action: str, entity: str, entity_id: int | None, text: str,
    before: dict | None = None, after: dict | None = None, filial_id: int | None = None,
) -> None:
    if before is not None and after is not None:
        changed = {k for k in set(before) | set(after) if before.get(k) != after.get(k)}
        if not changed:
            return
    db.add(ActivityLog(
        user_id=user.id if user else None, role=user.role if user else None, filial_id=filial_id,
        action=action, entity=entity, entity_id=entity_id, before=before, after=after, text=text[:500],
    ))


def kg(v: Decimal) -> str:
    s = f"{v}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s.replace(".", ",")


def som(v: int | None) -> str:
    return f"{(v or 0):,}".replace(",", " ")
