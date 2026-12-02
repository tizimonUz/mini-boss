from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.database.config import settings
from app.schemas.base import UtcVaqt, Sxema


class PullJavob(BaseModel):
    server_vaqti: UtcVaqt        # UTC
    keyingi_kursor: str           # keyingi /sync/pull?kursor=... uchun shuni saqlang (o'zgartirmasdan)
    yana_bor: bool                # true: hammasi sig'madi, darhol keyingi_kursor bilan yana so'rang
    jadvallar: dict[str, list[dict[str, Any]]]   # jadval → o'zgargan yozuvlar (id bo'yicha upsert qiling)
    ochirilganlar: dict[str, list[int]]          # jadval → butunlay o'chirilgan id'lar


class SyncAmal(Sxema):
    """Offline navbatdagi bitta amal. `malumot` ichida uuid bo'lsa, takror yuborilganda ikki marta yozilmaydi."""

    id: str = Field(min_length=1, max_length=64)     # ilovaning o'z navbat id'si (javobda qaytadi)
    usul: Literal["POST", "PUT", "DELETE"]
    yol: str = Field(min_length=1, max_length=200)   # masalan "/sotuvlar" yoki "/ish-yozuvlari/15"
    malumot: dict[str, Any] | None = None


class PushSorov(Sxema):
    amallar: list[SyncAmal] = Field(min_length=1, max_length=settings.SYNC_PUSH_LIMIT)


class AmalNatija(BaseModel):
    id: str
    holat: Literal["ok", "rad_etildi", "xato"]
    # ok: bajarildi · rad_etildi: qoida buzilgan (masalan, omborda yetarli emas) — foydalanuvchiga ko'rsating, qayta yubormang
    # xato: server vaqtincha xatosi — keyinroq qayta yuboring
    status_code: int
    javob: Any = None


class PushJavob(BaseModel):
    natijalar: list[AmalNatija]
