from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app import audit
from app.db import get_db
from app.deps import Page, access
from app.errors import conflict, not_found, validation
from app.models import ROLE_NAMES, Filial, User
from app.perms import Access
from app.phone import normalize as phone_key
from app.phone import pretty
from app.routers.auth import UserOut, revoke_all, user_out
from app.schemas import In, Name, Ok, PageOut, RoleCode
from app.security import hash_password

router = APIRouter(prefix="/users", tags=["Foydalanuvchilar"])

Password = Field(min_length=4, max_length=128, description="Kamida 4 belgi")
PhoneIn = Field(min_length=5, max_length=30, description="Telefon raqami — u bilan tizimga kiriladi",
                examples=["90 000 00 01"])


class UserCreate(In):
    full_name: Name
    phone: str = PhoneIn
    password: str = Password
    role: RoleCode
    filial_id: int | None = None
    model_config = {"json_schema_extra": {"examples": [{
        "full_name": "Ali Valiyev", "phone": "90 000 00 01", "password": "12345678",
        "role": "assistant_manager", "filial_id": 2}]}}


class UserPatch(In):
    full_name: Name | None = None
    phone: str | None = Field(None, min_length=5, max_length=30, description="Yangi telefon raqami")
    role: RoleCode | None = None
    filial_id: int | None = None
    is_active: bool | None = None


class PasswordIn(In):
    password: str = Password


def check_role_filial(db: Session, role: str, filial_id: int | None) -> None:
    """Boshliq va sotuvchi filialsiz; bosh manager va omborchi — asosiy filial; yordamchi — 2- yoki 3-filial."""
    if role in ("boss", "seller"):
        if filial_id is not None:
            raise validation(f"{ROLE_NAMES[role]} filialga bog'lanmaydi (filial_id = null)", {"field": "filial_id"})
        return
    if filial_id is None:
        raise validation(f"{ROLE_NAMES[role]} uchun filial_id majburiy", {"field": "filial_id"})
    f = db.get(Filial, filial_id)
    if f is None:
        raise validation("Filial topilmadi", {"field": "filial_id"})
    if role in ("head_manager", "storekeeper") and not f.is_main:
        raise validation(f"{ROLE_NAMES[role]} faqat asosiy filialga biriktiriladi", {"field": "filial_id"})
    if role == "assistant_manager" and f.is_main:
        raise validation("Yordamchi manager asosiy bo'lmagan filialga biriktiriladi", {"field": "filial_id"})


@router.get("", response_model=PageOut[UserOut], summary="Foydalanuvchilar ro'yxati")
def list_users(
    pg: Page = Depends(), q: str | None = Query(None), role: RoleCode | None = None,
    filial_id: int | None = None, is_active: bool | None = None,
    _: Access = Depends(access("users")), db: Session = Depends(get_db),
):
    stmt = select(User)
    if q:
        digits = "".join(ch for ch in q if ch.isdigit())
        conds = [User.full_name.contains(q), User.phone.contains(q)]
        if digits:
            conds.append(User.login.contains(digits))
        stmt = stmt.where(or_(*conds))
    if role:
        stmt = stmt.where(User.role == role)
    if filial_id is not None:
        stmt = stmt.where(User.filial_id == filial_id)
    if is_active is not None:
        stmt = stmt.where(User.is_active == is_active)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(User.id).offset(pg.offset).limit(pg.limit)).all()
    return PageOut(items=[user_out(db, u) for u in rows], total=total or 0)


@router.post("", response_model=UserOut, status_code=201, summary="Foydalanuvchi yaratish (faqat boshliq)")
def create_user(data: UserCreate, acc: Access = Depends(access("users")), db: Session = Depends(get_db)):
    check_role_filial(db, data.role, data.filial_id)
    key = phone_key(data.phone)
    if db.scalar(select(User.id).where(User.login == key)):
        raise conflict("PHONE_TAKEN", "Bu telefon raqami band", {"field": "phone"})
    u = User(full_name=data.full_name, phone=pretty(key), login=key, password_hash=hash_password(data.password),
             role=data.role, filial_id=data.filial_id, is_active=True, created_by=acc.user.id)
    db.add(u)
    db.flush()
    audit.log(db, acc.user, "create", "user", u.id, f"Foydalanuvchi qo'shdi: {u.full_name} ({ROLE_NAMES[u.role]})",
              after=audit.snap(u), filial_id=u.filial_id)
    db.commit()
    return user_out(db, u)


@router.get("/{user_id}", response_model=UserOut, summary="Foydalanuvchi")
def get_user(user_id: int, _: Access = Depends(access("users")), db: Session = Depends(get_db)):
    u = db.get(User, user_id)
    if u is None:
        raise not_found("Foydalanuvchi")
    return user_out(db, u)


@router.patch("/{user_id}", response_model=UserOut, summary="Tahrirlash, bloklash (is_active)")
def patch_user(user_id: int, data: UserPatch, acc: Access = Depends(access("users")), db: Session = Depends(get_db)):
    u = db.scalar(select(User).where(User.id == user_id).with_for_update())
    if u is None:
        raise not_found("Foydalanuvchi")
    before = audit.snap(u)
    fields = data.model_dump(exclude_unset=True)
    for key in ("full_name", "is_active", "role", "phone"):
        if key in fields and fields[key] is None:
            raise validation(f"{key} bo'sh bo'lishi mumkin emas", {"field": key})
    if "phone" in fields:
        key = phone_key(fields.pop("phone"))
        if db.scalar(select(User.id).where(User.login == key, User.id != u.id)):
            raise conflict("PHONE_TAKEN", "Bu telefon raqami band", {"field": "phone"})
        u.login, u.phone = key, pretty(key)
    role = fields.get("role", u.role)
    filial_id = fields["filial_id"] if "filial_id" in fields else u.filial_id
    if "role" in fields or "filial_id" in fields:
        check_role_filial(db, role, filial_id)
    if u.id == acc.user.id and (fields.get("is_active") is False or role != "boss"):
        raise conflict("SELF_LOCK", "O'zingizni bloklay yoki rolingizni o'zgartira olmaysiz")
    for k, v in fields.items():
        setattr(u, k, v)
    if "role" in fields or "filial_id" in fields or fields.get("is_active") is False:
        # Huquqlar o'zgardi yoki bloklandi — barcha sessiyalar shu zahoti bekor bo'ladi.
        u.token_version += 1
        revoke_all(db, u.id)
    action = "block" if fields.get("is_active") is False and before["is_active"] else "update"
    text = f"Foydalanuvchini blokladi: {u.full_name}" if action == "block" else f"Foydalanuvchini tahrirladi: {u.full_name}"
    audit.log(db, acc.user, action, "user", u.id, text, before=before, after=audit.snap(u), filial_id=u.filial_id)
    db.commit()
    return user_out(db, u)


@router.post("/{user_id}/reset-password", response_model=Ok, summary="Yangi parol o'rnatish (boshliq)",
             description="Boshliq istalgan foydalanuvchining parolini o'zgartiradi (kamida 4 belgi). O'sha "
                         "foydalanuvchining barcha sessiyalari bekor qilinadi.")
def reset_password(user_id: int, data: PasswordIn, acc: Access = Depends(access("users")),
                   db: Session = Depends(get_db)):
    u = db.scalar(select(User).where(User.id == user_id).with_for_update())
    if u is None:
        raise not_found("Foydalanuvchi")
    u.password_hash = hash_password(data.password)
    u.failed_attempts = 0
    u.blocked_until = None
    u.token_version += 1
    revoke_all(db, u.id)
    audit.log(db, acc.user, "update", "user", u.id, f"Parolni tikladi: {u.full_name}", filial_id=u.filial_id)
    db.commit()
    return Ok()
