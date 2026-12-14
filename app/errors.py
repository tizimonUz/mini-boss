"""Yagona xato formati: {"error": {"code", "message", "details"}}."""
import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("tikuv.errors")


class AppError(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details


def unauthorized(message: str = "Avtorizatsiyadan o'tilmagan") -> AppError:
    return AppError(401, "UNAUTHORIZED", message)


def forbidden(message: str = "Bu amal uchun ruxsat yo'q") -> AppError:
    return AppError(403, "FORBIDDEN", message)


def not_found(what: str = "Yozuv") -> AppError:
    return AppError(404, "NOT_FOUND", f"{what} topilmadi")


def validation(message: str, details: dict | None = None) -> AppError:
    return AppError(422, "VALIDATION_ERROR", message, details)


def conflict(code: str, message: str, details: dict | None = None) -> AppError:
    return AppError(409, code, message, details)


def fmt_num(value: Any) -> str:
    """12.500 -> "12,5"; 15.000 -> "15" (xabarlar uchun)."""
    s = f"{value}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s.replace(".", ",")


def insufficient(available: Any, requested: Any, unit: str = "") -> AppError:
    u = f" {unit}" if unit else ""
    if unit == "kg":
        from decimal import Decimal
        available, requested = (Decimal(str(x)).quantize(Decimal("0.001")) for x in (available, requested))
    return conflict(
        "INSUFFICIENT_STOCK",
        f"Qoldiq yetarli emas: {fmt_num(available)}{u} bor, {fmt_num(requested)}{u} so'raldi",
        {"available": str(available), "requested": str(requested)},
    )


def body(code: str, message: str, details: Any = None) -> dict:
    return {"error": {"code": code, "message": message, "details": details}}


_PYDANTIC_UZ = {
    "missing": "Majburiy maydon",
    "int_parsing": "Butun son bo'lishi kerak",
    "int_type": "Butun son bo'lishi kerak",
    "int_from_float": "Butun son bo'lishi kerak",
    "decimal_parsing": "Son bo'lishi kerak",
    "decimal_type": "Son bo'lishi kerak",
    "decimal_max_places": "Kasr qismi juda uzun",
    "decimal_max_digits": "Son juda katta",
    "float_parsing": "Son bo'lishi kerak",
    "string_type": "Matn bo'lishi kerak",
    "string_too_short": "Juda qisqa",
    "string_too_long": "Juda uzun",
    "string_pattern_mismatch": "Format noto'g'ri",
    "greater_than": "Qiymat juda kichik",
    "greater_than_equal": "Qiymat juda kichik",
    "less_than": "Qiymat juda katta",
    "less_than_equal": "Qiymat juda katta",
    "date_parsing": "Sana YYYY-MM-DD formatida bo'lishi kerak",
    "date_from_datetime_parsing": "Sana YYYY-MM-DD formatida bo'lishi kerak",
    "date_type": "Sana YYYY-MM-DD formatida bo'lishi kerak",
    "bool_parsing": "true yoki false bo'lishi kerak",
    "bool_type": "true yoki false bo'lishi kerak",
    "literal_error": "Ruxsat etilmagan qiymat",
    "enum": "Ruxsat etilmagan qiymat",
    "list_type": "Ro'yxat bo'lishi kerak",
    "too_short": "Ro'yxat bo'sh bo'lmasligi kerak",
    "too_long": "Ro'yxat juda uzun",
    "extra_forbidden": "Noma'lum maydon",
    "json_invalid": "JSON noto'g'ri",
    "model_attributes_type": "Obyekt bo'lishi kerak",
    "dict_type": "Obyekt bo'lishi kerak",
    "uuid_parsing": "UUID formatida bo'lishi kerak",
}


def _field(loc: tuple) -> str:
    parts = [str(p) for p in loc if p not in ("body", "query", "path", "header")]
    return ".".join(parts) or "body"


def install(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError):
        return JSONResponse(body(exc.code, exc.message, exc.details), status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        fields = []
        for e in exc.errors():
            msg = _PYDANTIC_UZ.get(e.get("type", ""))
            if msg is None:
                raw = str(e.get("msg", ""))
                msg = raw.split(", ", 1)[1] if raw.startswith("Value error, ") else "Noto'g'ri qiymat"
            fields.append({"field": _field(tuple(e.get("loc", ()))), "message": msg})
        first = fields[0] if fields else {"field": "body", "message": "Noto'g'ri qiymat"}
        return JSONResponse(
            body("VALIDATION_ERROR", f"{first['field']}: {first['message']}", {"fields": fields}),
            status_code=422,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException):
        codes = {401: ("UNAUTHORIZED", "Avtorizatsiyadan o'tilmagan"), 403: ("FORBIDDEN", "Ruxsat yo'q"),
                 404: ("NOT_FOUND", "Manzil topilmadi"), 405: ("METHOD_NOT_ALLOWED", "Bu metod ruxsat etilmagan")}
        code, msg = codes.get(exc.status_code, ("HTTP_ERROR", str(exc.detail)))
        return JSONResponse(body(code, msg), status_code=exc.status_code, headers=getattr(exc, "headers", None))

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception):
        log.exception("5xx %s %s", request.method, request.url.path)
        return JSONResponse(body("INTERNAL_ERROR", "Serverda kutilmagan xato"), status_code=500)
