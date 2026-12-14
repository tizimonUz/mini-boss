from collections.abc import Callable
from datetime import date

from fastapi import Depends, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import today
from app.db import get_db
from app.errors import unauthorized, validation
from app.models import User
from app.perms import Access
from app.security import decode_access

bearer = HTTPBearer(auto_error=False)


def current_user(
    cred: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)
) -> User:
    """Tartib: token -> foydalanuvchi (faol, token versiyasi) -> keyin rol va filial."""
    if cred is None or cred.scheme.lower() != "bearer":
        raise unauthorized("Token yuborilmagan")
    payload = decode_access(cred.credentials)
    user = db.get(User, int(payload["sub"]))
    if user is None or not user.is_active:
        raise unauthorized("Foydalanuvchi bloklangan yoki topilmadi")
    if payload.get("tv") != user.token_version:
        raise unauthorized("Sessiya bekor qilingan, qayta kiring")
    return user


def access(resource: str) -> Callable[..., Access]:
    def dep(user: User = Depends(current_user)) -> Access:
        return Access(user, resource)

    dep.__name__ = f"access_{resource}"
    return dep


class Page:
    def __init__(self, page: int = Query(1, ge=1), limit: int = Query(50, ge=1, le=500)):
        self.page = page
        self.limit = limit

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.limit


class Period:
    def __init__(self, from_: date | None = Query(None, alias="from"), to: date | None = Query(None)):
        if from_ and to and from_ > to:
            raise validation("from sanasi to sanasidan keyin bo'lishi mumkin emas")
        self.from_ = from_
        self.to = to


def not_future(d: date, field: str = "date") -> date:
    if d > today():
        raise validation(f"{field}: kelajakdagi sana kiritib bo'lmaydi", {"field": field})
    return d
