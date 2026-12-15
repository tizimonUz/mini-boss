import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app import errors
from app.config import settings
from app.idempotency import IdempotencyMiddleware
from app.routers import (
    auth,
    batches,
    cash,
    common,
    models_,
    payroll,
    production,
    sales,
    stats,
    users,
    warehouse,
    workers,
)


def _logging() -> None:
    Path(settings.log_dir).mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    err = RotatingFileHandler(Path(settings.log_dir) / "errors.log", maxBytes=5_000_000, backupCount=5,
                              encoding="utf-8")
    err.setLevel(logging.ERROR)
    err.setFormatter(fmt)
    root = logging.getLogger("tikuv")
    root.setLevel(logging.INFO)
    if not any(isinstance(h, RotatingFileHandler) for h in root.handlers):
        root.addHandler(err)


DESCRIPTION = """
Tikuv sexi (3 filial) backend API.

* Avtorizatsiya: `Authorization: Bearer <access_token>` (access 15 daqiqa, refresh 30 kun, rotatsiya).
* Barcha POST so'rovlarda (`/auth/*` dan tashqari) `Idempotency-Key: <uuid>` sarlavhasi majburiy.
* Ro'yxatlar: `?page=1&limit=50` → `{"items": [...], "total": 123}`. Umumiy filtrlar: `filial_id`, `from`, `to`, `q`.
* Xato formati: `{"error": {"code": "...", "message": "...", "details": {...}}}`.
* Pul: so'm — butun son; dollar va kurs — 2 xonali kasr; kg — 3 xonali kasr (JSON'da satr: `"12.500"`).
* Vaqt: Asia/Tashkent; sana `YYYY-MM-DD`, vaqt ISO 8601.

Xato kodlari: VALIDATION_ERROR, UNAUTHORIZED, FORBIDDEN, NOT_FOUND, INSUFFICIENT_STOCK, STAGE_QTY_EXCEEDED,
STAGE_DISABLED, MODEL_LOCKED, PRICE_NOT_SET, HAS_DEPENDENTS, LOGIN_BLOCKED; qo'shimcha: RATE_UNAVAILABLE,
LOGIN_TAKEN, SELF_LOCK, ALREADY_CANCELLED, REQUEST_IN_PROGRESS, FILE_TOO_LARGE, INTERNAL_ERROR.
"""


def create_app() -> FastAPI:
    _logging()
    app = FastAPI(title="Tikuv sexi API", version="1.0.0", description=DESCRIPTION,
                  docs_url="/docs", redoc_url="/redoc", openapi_url="/api/v1/openapi.json")
    errors.install(app)
    app.add_middleware(IdempotencyMiddleware)
    if settings.cors_list:
        app.add_middleware(CORSMiddleware, allow_origins=settings.cors_list, allow_credentials=False,
                           allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
                           allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
                           expose_headers=["Idempotent-Replayed"])
    prefix = "/api/v1"
    for r in (auth.router, auth.me_router, users.router, common.router, warehouse.router, workers.router,
              models_.router, batches.router, production.router, cash.router, sales.router, payroll.router, stats.router, stats.activity_router):
        app.include_router(r, prefix=prefix)
    media = Path(settings.media_dir)
    media.mkdir(parents=True, exist_ok=True)
    app.mount(settings.media_url, StaticFiles(directory=media), name="media")
    return app


app = create_app()
