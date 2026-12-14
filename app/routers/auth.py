from datetime import timedelta

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import audit
from app.config import now, settings
from app.db import get_db
from app.deps import current_user
from app.errors import AppError, unauthorized
from app.models import Filial, RefreshToken, User
from app.schemas import In, Ok, Out, RoleCode
from app.security import (
    DUMMY_HASH,
    create_access,
    hash_refresh,
    new_refresh,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["Kirish"])
me_router = APIRouter(tags=["Kirish"])


class LoginIn(In):
    login: str = Field(min_length=1, max_length=50, examples=["boss"])
    password: str = Field(min_length=1, max_length=128, examples=["parol1234"])


class RefreshIn(In):
    refresh: str = Field(min_length=10, max_length=200)


class UserOut(Out):
    id: int
    full_name: str
    phone: str | None
    login: str
    role: RoleCode
    filial_id: int | None
    filial_name: str | None = None
    is_active: bool


class TokensOut(BaseModel):
    access: str
    refresh: str
    token_type: str = "bearer"
    expires_in: int = Field(description="Access token amal qilish muddati (soniya)")
    user: UserOut


def user_out(db: Session, user: User) -> UserOut:
    out = UserOut.model_validate(user)
    if user.filial_id:
        f = db.get(Filial, user.filial_id)
        out.filial_name = f.name if f else None
    return out


def issue_tokens(db: Session, user: User) -> TokensOut:
    access, exp = create_access(user.id, user.role, user.filial_id, user.token_version)
    refresh, h = new_refresh()
    db.add(RefreshToken(user_id=user.id, token_hash=h, expires_at=now() + timedelta(days=settings.refresh_days)))
    return TokensOut(access=access, refresh=refresh, expires_in=exp, user=user_out(db, user))


def revoke_all(db: Session, user_id: int) -> None:
    db.execute(update(RefreshToken).where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
               .values(revoked_at=now()))


@router.post("/login", response_model=TokensOut, summary="Login va parol → access, refresh, user",
             responses={401: {"description": "Login yoki parol noto'g'ri"},
                        429: {"description": "5 marta noto'g'ri — 15 daqiqaga bloklangan (LOGIN_BLOCKED)"}})
def login(data: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.login == data.login.strip()).with_for_update())
    if user is None:
        verify_password(data.password, DUMMY_HASH)
        raise unauthorized("Login yoki parol noto'g'ri")
    t = now()
    if user.blocked_until and user.blocked_until > t:
        minutes = max(1, int((user.blocked_until - t).total_seconds() // 60) + 1)
        raise AppError(429, "LOGIN_BLOCKED", f"Ko'p marta noto'g'ri parol kiritildi. {minutes} daqiqadan keyin "
                       "urinib ko'ring", {"retry_after_minutes": minutes})
    if not verify_password(data.password, user.password_hash):
        user.failed_attempts += 1
        if user.failed_attempts >= settings.login_max_attempts:
            user.failed_attempts = 0
            user.blocked_until = t + timedelta(minutes=settings.login_block_minutes)
            db.commit()
            raise AppError(429, "LOGIN_BLOCKED", f"Ketma-ket {settings.login_max_attempts} marta noto'g'ri parol. "
                           f"Login {settings.login_block_minutes} daqiqaga bloklandi",
                           {"retry_after_minutes": settings.login_block_minutes})
        db.commit()
        raise unauthorized("Login yoki parol noto'g'ri")
    if not user.is_active:
        db.commit()
        raise unauthorized("Foydalanuvchi bloklangan")
    user.failed_attempts = 0
    user.blocked_until = None
    tokens = issue_tokens(db, user)
    audit.log(db, user, "login", "user", user.id, f"Tizimga kirdi: {user.full_name}", filial_id=user.filial_id)
    db.commit()
    return tokens


@router.post("/refresh", response_model=TokensOut, summary="Refresh token → yangi juftlik (rotatsiya)")
def refresh(data: RefreshIn, db: Session = Depends(get_db)):
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_refresh(data.refresh))
                    .with_for_update())
    if row is None:
        raise unauthorized("Refresh token noto'g'ri")
    if row.revoked_at is not None:
        # Eski (allaqachon almashtirilgan) token qayta ishlatildi — o'g'irlangan bo'lishi mumkin.
        revoke_all(db, row.user_id)
        db.commit()
        raise unauthorized("Refresh token bekor qilingan, qayta kiring")
    if row.expires_at <= now():
        raise unauthorized("Refresh token muddati tugagan, qayta kiring")
    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        raise unauthorized("Foydalanuvchi bloklangan")
    row.revoked_at = now()
    tokens = issue_tokens(db, user)
    db.commit()
    return tokens


@router.post("/logout", response_model=Ok, summary="Refresh tokenni bekor qilish")
def logout(data: RefreshIn, db: Session = Depends(get_db)):
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_refresh(data.refresh)))
    if row is not None and row.revoked_at is None:
        row.revoked_at = now()
        db.commit()
    return Ok()


@me_router.get("/me", response_model=UserOut, summary="Joriy foydalanuvchi, roli, filiali")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return user_out(db, user)
