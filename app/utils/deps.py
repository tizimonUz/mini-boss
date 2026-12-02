"""FastAPI dependency'lari: kim kirgan, roli to'g'rimi, so'rovlar chegarasi."""
import secrets
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import date, timedelta

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.database.config import settings
from app.models import BoshqaruvchiBolim, Foydalanuvchi, KirishSessiyasi
from app.models.enums import KIRADIGAN_ROLLAR, NAZORATCHILAR, Rol
from app.services.audit import audit_kontekst
from app.utils.security import ICHKI_SYNC_KALITI, TokenXato, access_token_och, bugun, hozir

_bearer = HTTPBearer(auto_error=False)

_401 = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Сессия тугаган, қайта киринг",
    headers={"WWW-Authenticate": "Bearer"},
)


@dataclass
class Joriy:
    """Kirgan foydalanuvchi va uning joriy sessiyasi."""

    foydalanuvchi: Foydalanuvchi
    sessiya: KirishSessiyasi


async def joriy_sessiya(
    request: Request,
    cred: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> Joriy:
    if cred is None:
        raise _401
    try:
        payload = access_token_och(cred.credentials)
    except TokenXato:
        raise _401

    # Rol tokendan emas, BAZADAN olinadi: bos rolni o'zgartirsa, darrov kuchga kiradi
    f = await db.get(Foydalanuvchi, int(payload["sub"]))
    if f is None or not f.faol or f.rol not in KIRADIGAN_ROLLAR:  # tikuvchiga aylantirilsa ham darrov chiqadi
        raise _401

    # Chiqib ketgan yoki bos chiqarib yuborgan sessiyaning tokeni ham darrov ishlamay qoladi
    s = await db.get(KirishSessiyasi, int(payload["sid"]))
    if (
        s is None
        or s.foydalanuvchi_id != f.id
        or s.bekor_qilingan is not None
        or s.tugash_vaqti <= hozir()
    ):
        raise _401
    # Shu so'rovdagi barcha o'zgarishlar audit jurnaliga shu foydalanuvchi nomidan yoziladi
    audit_kontekst(db, f.id, request.client.host if request.client else None)
    # /sync/push ichidan kelgan so'rov (offline yozilgan amal): sana bo'yicha biroz yumshoqroq qoida
    if secrets.compare_digest(request.headers.get("x-ichki-sync", ""), ICHKI_SYNC_KALITI):
        db.sync_session.info["offline_sync"] = True
    return Joriy(f, s)


def eng_erta_sana(db: AsyncSession) -> date:
    """Boshqaruvchi/sotuvchi qaysi sanadan boshlab yoza/tuzata oladi.
    Oddiy so'rov: faqat bugun. Offline sinxron (/sync/push): bugun va oxirgi SYNC_ORQAGA_KUN kun."""
    if db.sync_session.info.get("offline_sync"):
        return bugun() - timedelta(days=settings.SYNC_ORQAGA_KUN)
    return bugun()


async def joriy_foydalanuvchi(j: Joriy = Depends(joriy_sessiya)) -> Foydalanuvchi:
    return j.foydalanuvchi


def rol_kerak(*rollar: Rol):
    """Ishlatilishi: f = Depends(rol_kerak(Rol.bos, Rol.admin))"""

    async def tekshir(f: Foydalanuvchi = Depends(joriy_foydalanuvchi)) -> Foydalanuvchi:
        if f.rol not in rollar:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Рухсат йўқ")
        return f

    return tekshir


async def ruxsatli_bolimlar(db: AsyncSession, f: Foydalanuvchi) -> set[int] | None:
    """Qaysi bo'limlar bilan ishlay oladi.
    bos, admin → None (cheklovsiz, hamma bo'limlar), boshqaruvchi → biriktirilgan bo'limlar,
    tikuvchi → faqat o'z bo'limi, sotuvchi → hech qaysi (bo'limlar bilan ishlamaydi)."""
    if f.rol in NAZORATCHILAR:
        return None
    if f.rol == Rol.boshqaruvchi:
        rows = await db.execute(
            select(BoshqaruvchiBolim.bolim_id).where(BoshqaruvchiBolim.boshqaruvchi_id == f.id)
        )
        return {r for (r,) in rows}
    if f.rol == Rol.tikuvchi and f.bolim_id is not None:
        return {f.bolim_id}
    return set()


# ---------- Rate limit ----------

class _IPLimit:
    """Oddiy "sirpanuvchi oyna" limiti, xotirada saqlanadi.
    Server bitta jarayonda ishlaganda yetarli. Bir nechta worker yoki server bo'lsa Redis'ga o'tkaziladi."""

    def __init__(self, soni: int, oyna_soniya: int = 60):
        self.soni = soni
        self.oyna = oyna_soniya
        self._urinishlar: dict[str, deque[float]] = defaultdict(deque)

    def __call__(self, request: Request) -> None:
        ip = request.client.host if request.client else "nomalum"
        endi = time.monotonic()
        q = self._urinishlar[ip]
        while q and q[0] <= endi - self.oyna:
            q.popleft()
        if len(q) >= self.soni:
            kutish = int(q[0] + self.oyna - endi) + 1
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "Жуда кўп уриниш. Бироздан кейин қайта уриниб кўринг",
                headers={"Retry-After": str(kutish)},
            )
        q.append(endi)

    def tozala(self) -> None:
        """Oxirgi urinishi oynadan eski bo'lgan IP'larni xotiradan olib tashlash (fon vazifasi chaqiradi)."""
        chegara = time.monotonic() - self.oyna
        for ip in [ip for ip, q in self._urinishlar.items() if not q or q[-1] <= chegara]:
            del self._urinishlar[ip]


kirish_limiti = _IPLimit(settings.KIRISH_LIMIT_DAQIQASIGA)
