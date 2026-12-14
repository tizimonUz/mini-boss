"""Seed: 3 ta filial va boshliq hisobi. Takroriy ishga tushirish xavfsiz.

    python -m app.seed
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import SessionLocal
from app.models import Filial, User
from app.phone import normalize, pretty
from app.security import hash_password

FILIALS = [(1, "1-filial", True), (2, "2-filial", False), (3, "3-filial", False)]


def seed(db: Session, boss_phone: str, boss_password: str) -> list[str]:
    done = []
    for fid, name, is_main in FILIALS:
        if db.get(Filial, fid) is None:
            db.add(Filial(id=fid, name=name, is_main=is_main))
            done.append(f"filial: {name}")
    db.flush()
    if db.scalar(select(User.id).where(User.role == "boss")) is None:
        if len(boss_password) < 4:
            raise SystemExit("SEED_BOSS_PASSWORD kamida 4 belgi bo'lishi kerak (.env)")
        key = normalize(boss_phone)
        db.add(User(full_name="Boshliq", login=key, phone=pretty(key), password_hash=hash_password(boss_password),
                    role="boss",
                    filial_id=None, is_active=True))
        done.append(f"boshliq: {pretty(key)}")
    db.commit()
    return done


if __name__ == "__main__":
    with SessionLocal() as s:
        result = seed(s, settings.seed_boss_phone, settings.seed_boss_password)
    print("\n".join(result) if result else "Hammasi allaqachon bor")
