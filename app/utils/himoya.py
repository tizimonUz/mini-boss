"""Butun ilova uchun himoya qatlami: xavfsizlik sarlavhalari, so'rov hajmi chegarasi, xatoliklarni xavfsiz qaytarish.

- Kutilmagan xatolikda klientga ichki ma'lumot (kod, jadval nomlari, SQL) CHIQMAYDI: faqat umumiy xabar va
  `xato_id`. To'liq tafsilot server logiga shu `xato_id` bilan yoziladi — muammoni topish uchun.
- Baza ishlamay qolsa 503 qaytadi: ilova buni "keyinroq qayta urinish kerak" deb tushunadi
  (/sync/push'da ham "xato" holati, ya'ni amal navbatda qoladi).
"""
import logging
import secrets

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError, OperationalError
from starlette.middleware.base import BaseHTTPMiddleware

from app.database.config import settings

log = logging.getLogger("mini_boss")

_SARLAVHALAR = {
    "X-Content-Type-Options": "nosniff",      # brauzer fayl turini "taxmin" qilmasin
    "X-Frame-Options": "DENY",                # boshqa sayt ichiga (iframe) joylab bo'lmasin
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}
# API faqat JSON va rasm beradi: hech qanday skript yoki tashqi resurs kerak emas
_CSP = "default-src 'none'; frame-ancestors 'none'"
_HUJJAT_YOLLARI = ("/docs", "/openapi.json")


class HimoyaMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        hajm = request.headers.get("content-length")
        if hajm and hajm.isdigit() and int(hajm) > settings.MAX_SOROV_MB * 1024 * 1024:
            return JSONResponse(
                {"detail": f"Сўров ҳажми {settings.MAX_SOROV_MB} МБ дан ошмаслиги керак"},
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            )
        javob = await call_next(request)
        for k, v in _SARLAVHALAR.items():
            javob.headers.setdefault(k, v)
        if not request.url.path.startswith(_HUJJAT_YOLLARI):
            javob.headers.setdefault("Content-Security-Policy", _CSP)
        # Shaxsiy ma'lumotlar (oylik, sotuv...) oraliq proksi yoki brauzer keshida qolmasin. Rasm o'z sarlavhasini qo'yadi
        javob.headers.setdefault("Cache-Control", "no-store")
        if request.url.scheme == "https":
            javob.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return javob


async def _baza_ishlamayapti(request: Request, exc: Exception) -> JSONResponse:
    xato_id = secrets.token_hex(4)
    log.error("Baza xatosi [%s] %s %s: %s", xato_id, request.method, request.url.path, exc.__class__.__name__)
    return JSONResponse(
        {"detail": "Маълумотлар базаси вақтинча ишламаяпти. Бироздан кейин қайта уриниб кўринг", "xato_id": xato_id},
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        headers={"Retry-After": "30"},
    )


async def _kutilmagan_xato(request: Request, exc: Exception) -> JSONResponse:
    xato_id = secrets.token_hex(4)
    log.exception("Kutilmagan xato [%s] %s %s", xato_id, request.method, request.url.path, exc_info=exc)
    return JSONResponse(
        {"detail": "Серверда кутилмаган хатолик. Илтимос, кейинроқ уриниб кўринг", "xato_id": xato_id},
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
    )


def ornat(app: FastAPI) -> None:
    app.add_middleware(HimoyaMiddleware)
    app.add_exception_handler(OperationalError, _baza_ishlamayapti)
    app.add_exception_handler(DBAPIError, _kutilmagan_xato)
    app.add_exception_handler(Exception, _kutilmagan_xato)
    if settings.CORS_MANBALAR:
        # Faqat Flutter WEB versiyasi uchun kerak (telefon va kompyuter ilovasiga CORS kerak emas)
        from fastapi.middleware.cors import CORSMiddleware

        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.CORS_MANBALAR,
            allow_methods=["GET", "POST", "PUT", "DELETE"],
            allow_headers=["Authorization", "Content-Type"],
        )
