"""Offline sinxronizatsiya va real-time.

Ilova uchun tartib:
1. Internet bor: WebSocket /ws ga ulanib turadi. "ozgarish" signali kelsa → GET /sync/pull?since=...
2. Internet yo'q: amallar telefondagi navbatga yoziladi (har birida uuid bilan).
3. Internet qaytdi: avval POST /sync/push (navbatdagi amallar), keyin GET /sync/pull.

Offline'da faqat shu amallar qilinadi (qolganlari internet talab qiladi):
yangi mijoz, sotuv, ish yozuvi, mato kirim/bichuvga/brak va ularni tuzatish/o'chirish.
"""
import asyncio
import re
from datetime import UTC, datetime

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, WebSocket, WebSocketDisconnect, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import SessionLocal, get_db
from app.models import Foydalanuvchi, KirishSessiyasi
from app.schemas.sync import AmalNatija, PullJavob, PushJavob, PushSorov
from app.services.realtime import menejer
from app.services.sync import KursorXato, pull
from app.utils.deps import Joriy, joriy_foydalanuvchi, joriy_sessiya
from app.utils.security import ICHKI_SYNC_KALITI, TokenXato, access_token_och, hozir

router = APIRouter(tags=["Sinxronizatsiya"])

# Offline navbatdan qabul qilinadigan amallar. Boshqa hech qanday yo'l /sync/push orqali bajarilmaydi.
_RUXSAT_ETILGAN = [
    (usul, re.compile(yol))
    for usul, yol in [
        ("POST", r"/mijozlar"),
        ("POST", r"/sotuvlar"), ("PUT", r"/sotuvlar/\d+"), ("DELETE", r"/sotuvlar/\d+"),
        ("POST", r"/ish-yozuvlari"), ("PUT", r"/ish-yozuvlari/\d+"), ("DELETE", r"/ish-yozuvlari/\d+"),
        ("POST", r"/ombor/(?:mato-kirim|bichuvga|brak)"),
        ("PUT", r"/ombor/mato-harakatlari/\d+"), ("DELETE", r"/ombor/mato-harakatlari/\d+"),
    ]
]


def _ruxsatmi(usul: str, yol: str) -> bool:
    return any(u == usul and r.fullmatch(yol) for u, r in _RUXSAT_ETILGAN)


@router.get("/sync/pull", response_model=PullJavob)
async def sync_pull(
    kursor: str | None = Query(default=None, max_length=4000,
                               description="Oldingi javobdagi keyingi_kursor. Birinchi marta bo'sh"),
    f: Foydalanuvchi = Depends(joriy_foydalanuvchi),
    db: AsyncSession = Depends(get_db),
):
    """Oxirgi sinxrondan beri o'zgargan hamma narsa (faqat foydalanuvchi ko'ra oladigani).
    `yana_bor: true` bo'lsa, ilova darhol `keyingi_kursor` bilan yana so'raydi."""
    try:
        return await pull(db, f, kursor)
    except KursorXato as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))


@router.post("/sync/push", response_model=PushJavob)
async def sync_push(body: PushSorov, request: Request, _: Joriy = Depends(joriy_sessiya)):
    """Offline navbatdagi amallarni bitta so'rovda yuborish. Tartib bilan bajariladi (avval mijoz, keyin unga sotuv).

    Har bir amal oddiy endpoint orqali, xuddi shu foydalanuvchi huquqi bilan bajariladi: barcha tekshiruvlar
    (rol, ombor qoldig'i, yopiq oylik davri...) amal qiladi. Bir amal rad etilsa ham, qolganlari bajariladi.
    Farqi bitta: admin/sotuvchi sanasi oxirgi SYNC_ORQAGA_KUN kun ichida bo'lgan yozuvni ham yubora oladi."""
    ip = request.client.host if request.client else "0.0.0.0"
    sarlavhalar = {"Authorization": request.headers["authorization"], "X-Ichki-Sync": ICHKI_SYNC_KALITI}
    natijalar: list[AmalNatija] = []
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=request.app, client=(ip, 0)), base_url="http://ichki"
    ) as ichki:
        for a in body.amallar:
            if not _ruxsatmi(a.usul, a.yol):
                natijalar.append(AmalNatija(id=a.id, holat="rad_etildi", status_code=status.HTTP_403_FORBIDDEN,
                                            javob={"detail": "Бу амал офлайн навбатда бажарилмайди"}))
                continue
            try:
                r = await ichki.request(a.usul, a.yol, json=a.malumot, headers=sarlavhalar)
            except Exception:
                natijalar.append(AmalNatija(id=a.id, holat="xato", status_code=500, javob=None))
                continue
            javob = r.json() if r.content and "json" in r.headers.get("content-type", "") else None
            holat = "ok" if r.status_code < 400 else ("xato" if r.status_code >= 500 else "rad_etildi")
            natijalar.append(AmalNatija(id=a.id, holat=holat, status_code=r.status_code, javob=javob))
    return PushJavob(natijalar=natijalar)


@router.websocket("/ws")
async def ws(websocket: WebSocket, token: str | None = None):
    """Real-time signal. Token: `?token=...` yoki `Authorization: Bearer ...` sarlavhasi.
    Access token muddati tugaganda ulanish 4001 kod bilan yopiladi: ilova tokenni yangilab qayta ulanadi.
    Ilova "ping" yuborsa, "pong" qaytadi."""
    sarlavha = websocket.headers.get("authorization", "")
    token = token or (sarlavha[7:] if sarlavha.lower().startswith("bearer ") else None)
    try:
        payload = access_token_och(token or "")
    except TokenXato:
        await websocket.close(code=4001, reason="token")
        return
    async with SessionLocal() as db:
        f = await db.get(Foydalanuvchi, int(payload["sub"]))
        s = await db.get(KirishSessiyasi, int(payload["sid"]))
        if (f is None or not f.faol or s is None or s.foydalanuvchi_id != f.id
                or s.bekor_qilingan is not None or s.tugash_vaqti <= hozir()):
            await websocket.close(code=4001, reason="sessiya")
            return
        rol = f.rol

    await websocket.accept()
    menejer.qosh(websocket, rol)
    await websocket.send_json({"tur": "salom", "rol": rol.value})
    qolgan = payload["exp"] - datetime.now(UTC).timestamp()
    try:
        async with asyncio.timeout(max(qolgan, 0)):
            while True:
                if await websocket.receive_text() == "ping":
                    await websocket.send_text("pong")
    except TimeoutError:
        await websocket.close(code=4001, reason="token eskirdi")
    except WebSocketDisconnect:
        pass
    finally:
        menejer.ochir(websocket)
