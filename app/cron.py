"""Fon vazifalari (alohida jarayon: `python -m app.cron`).

* 00:10 (Toshkent) — Markaziy bankdan USD kursi; xato bo'lsa har soatda qayta urinadi.
* 03:00 — bazaning zaxira nusxasi (mysqldump, 14 kun saqlanadi).
* Har soat — eskirgan Idempotency-Key va refresh tokenlarni tozalash.
"""
import logging
import time
from datetime import datetime, timedelta

from sqlalchemy import delete

from app.backup import make_backup
from app.config import TASHKENT, now
from app.currency import CbuError, fetch_and_store_today
from app.db import SessionLocal
from app.idempotency import cleanup
from app.models import RefreshToken

log = logging.getLogger("tikuv.cron")


def _next_at(hour: int, minute: int, after: datetime) -> datetime:
    t = after.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return t if t > after else t + timedelta(days=1)


def fetch_rate() -> bool:
    try:
        with SessionLocal() as db:
            d, r = fetch_and_store_today(db)
        log.info("Kurs olindi: %s = %s", d, r)
        return True
    except CbuError as e:
        log.warning("Kurs olinmadi: %s", e)
        return False


def housekeeping() -> None:
    with SessionLocal() as db:
        n = cleanup(db)
        db.execute(delete(RefreshToken).where(RefreshToken.expires_at < now() - timedelta(days=1)))
        db.commit()
    if n:
        log.info("Eskirgan idempotency kalitlari: %s", n)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    t = datetime.now(TASHKENT)
    rate_due = t if not fetch_rate() else _next_at(0, 10, t)
    if rate_due == t:
        rate_due = t + timedelta(hours=1)
    backup_due = _next_at(3, 0, t)
    house_due = t
    while True:
        t = datetime.now(TASHKENT)
        if t >= rate_due:
            rate_due = _next_at(0, 10, t) if fetch_rate() else t + timedelta(hours=1)
        if t >= backup_due:
            try:
                log.info("Zaxira: %s", make_backup())
            except Exception:  # noqa: BLE001
                log.exception("Zaxira olinmadi")
            backup_due = _next_at(3, 0, t)
        if t >= house_due:
            try:
                housekeeping()
            except Exception:  # noqa: BLE001
                log.exception("Tozalash xatosi")
            house_due = t + timedelta(hours=1)
        time.sleep(30)


if __name__ == "__main__":
    main()
