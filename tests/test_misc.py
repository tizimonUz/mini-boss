from datetime import timedelta
from pathlib import Path

from conftest import BOSS_PASSWORD, err, ok
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import cron
from app.config import now, settings, today
from app.db import SessionLocal
from app.main import app
from app.models import CurrencyRate, IdempotencyKey


def test_cron_fetch_rate(cbu):
    assert cron.fetch_rate() is True
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(CurrencyRate)) == 1
    cbu.down = True
    assert cron.fetch_rate() is False


def test_housekeeping_removes_old_keys(boss):
    ok(boss.post("/clients", {"full_name": "A"}), 201)
    with SessionLocal() as db:
        row = db.scalar(select(IdempotencyKey))
        row.created_at = now() - timedelta(hours=25)
        db.commit()
    cron.housekeeping()
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(IdempotencyKey)) == 0


def test_5xx_logged_separately(monkeypatch):
    from app.routers import common

    def boom(*a, **k):
        raise RuntimeError("sinov xatosi")

    monkeypatch.setattr(common, "get_rate", boom)
    with TestClient(app, raise_server_exceptions=False) as c:
        tok = ok(c.post("/api/v1/auth/login", json={"phone": "900000000", "password": BOSS_PASSWORD}))["access"]
        r = c.get("/api/v1/currency-rates", headers={"Authorization": f"Bearer {tok}"})
        e = err(r, 500, "INTERNAL_ERROR")
        assert "sinov" not in e["message"]  # ichki tafsilot foydalanuvchiga chiqmaydi
    log = Path(settings.log_dir) / "errors.log"
    assert "sinov xatosi" in log.read_text(encoding="utf-8")


def test_today_helper():
    assert today() <= (now() + timedelta(days=1)).date()
