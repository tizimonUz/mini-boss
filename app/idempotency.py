"""Idempotency-Key: barcha POST so'rovlarda majburiy (/auth/* bundan mustasno).

Shu kalit bilan 24 soat ichida qayta kelgan so'rovga birinchi javob qaytariladi.
Kalit foydalanuvchi bo'yicha ajratiladi. 401 va 5xx javoblar saqlanmaydi — token
yangilangandan keyin xuddi shu kalit bilan qayta yuborish mumkin bo'lishi uchun.
"""
import uuid
from datetime import timedelta

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import now
from app.db import SessionLocal
from app.errors import body
from app.models import IdempotencyKey
from app.security import peek_user_id

PREFIX = "/api/v1/"
EXEMPT = ("/api/v1/auth/",)
TTL = timedelta(hours=24)


def _user_key(request: Request) -> int:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return peek_user_id(auth[7:].strip()) or 0
    return 0


def _begin(key: str, user_key: int, method_path: str) -> tuple[str, IdempotencyKey | None]:
    with SessionLocal() as db:
        row = db.scalar(select(IdempotencyKey).where(IdempotencyKey.key == key, IdempotencyKey.user_key == user_key))
        if row is not None:
            if row.created_at < now() - TTL:
                db.delete(row)
                db.commit()
            elif row.status is None:
                return "busy", None
            else:
                return "replay", row
        try:
            db.add(IdempotencyKey(key=key, user_key=user_key, user_id=user_key or None, method_path=method_path))
            db.commit()
        except IntegrityError:
            return "busy", None
    return "new", None


def _finish(key: str, user_key: int, status: int, content_type: str | None, payload: bytes) -> None:
    with SessionLocal() as db:
        row = db.scalar(select(IdempotencyKey).where(IdempotencyKey.key == key, IdempotencyKey.user_key == user_key))
        if row is None:
            return
        if status == 401 or status >= 500:
            db.delete(row)
        else:
            row.status = status
            row.content_type = content_type
            row.response = payload.decode("utf-8", errors="replace")
        db.commit()


def _drop(key: str, user_key: int) -> None:
    with SessionLocal() as db:
        db.execute(delete(IdempotencyKey).where(IdempotencyKey.key == key, IdempotencyKey.user_key == user_key))
        db.commit()


def cleanup(db) -> int:
    res = db.execute(delete(IdempotencyKey).where(IdempotencyKey.created_at < now() - TTL))
    db.commit()
    return res.rowcount or 0


class IdempotencyMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if request.method != "POST" or not path.startswith(PREFIX) or path.startswith(EXEMPT):
            return await call_next(request)
        raw = request.headers.get("idempotency-key", "").strip()
        if not raw:
            return JSONResponse(body("VALIDATION_ERROR", "Idempotency-Key sarlavhasi majburiy",
                                     {"fields": [{"field": "Idempotency-Key", "message": "Majburiy"}]}), 422)
        try:
            key = str(uuid.UUID(raw))
        except ValueError:
            return JSONResponse(body("VALIDATION_ERROR", "Idempotency-Key UUID formatida bo'lishi kerak",
                                     {"fields": [{"field": "Idempotency-Key", "message": "UUID emas"}]}), 422)
        user_key = _user_key(request)
        state, row = await run_in_threadpool(_begin, key, user_key, f"POST {path}")
        if state == "busy":
            return JSONResponse(body("REQUEST_IN_PROGRESS", "Bu so'rov hali bajarilmoqda, biroz kuting"), 409)
        if state == "replay" and row is not None:
            return Response(content=(row.response or "").encode(), status_code=row.status or 200,
                            media_type=row.content_type, headers={"Idempotent-Replayed": "true"})
        try:
            response = await call_next(request)
        except Exception:
            await run_in_threadpool(_drop, key, user_key)
            raise
        chunks = [c async for c in response.body_iterator]  # type: ignore[attr-defined]
        payload = b"".join(c if isinstance(c, bytes) else c.encode() for c in chunks)
        await run_in_threadpool(_finish, key, user_key, response.status_code,
                                response.headers.get("content-type"), payload)
        headers = {k: v for k, v in response.headers.items() if k.lower() != "content-length"}
        return Response(content=payload, status_code=response.status_code, headers=headers)
