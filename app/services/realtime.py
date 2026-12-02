"""Real-time: biror narsa o'zgarsa, ulangan qurilmalarga darhol signal ("yangi ma'lumot bor").

- Signal ichida ma'lumotning O'ZI YO'Q, faqat jadval nomi: {"tur": "ozgarish", "jadvallar": ["sotuvlar"]}.
  Qurilma signalni olgach /sync/pull qiladi va o'z huquqi doirasidagina ma'lumot oladi.
- Har bir qurilmaga faqat uning roli ko'ra oladigan jadvallar haqida signal boradi (tikuvchiga "sotuvlar" bormaydi).
- Signal faqat COMMIT bo'lgandan keyin yuboriladi: bekor bo'lgan (rollback) amal haqida xabar ketmaydi.

Eslatma: ulanishlar ro'yxati shu jarayon xotirasida. Server bir nechta worker/serverda ishlasa,
signal Redis pub/sub orqali tarqatiladi (serverga chiqarish bosqichida).
"""
import asyncio

from fastapi import WebSocket
from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

from app.models.enums import Rol
from app.services.sync import JADVAL_ROLLARI, JADVAL_TAXALLUSI

_KALIT = "ozgargan_jadvallar"
_LOGIN_MAYDONLARI = {"oxirgi_kirish", "xato_urinishlar", "bloklangan_gacha", "yangilangan"}


class Ulanishlar:
    def __init__(self) -> None:
        self._ul: dict[WebSocket, Rol] = {}
        self._vazifalar: set[asyncio.Task] = set()

    def qosh(self, ws: WebSocket, rol: Rol) -> None:
        self._ul[ws] = rol

    def ochir(self, ws: WebSocket) -> None:
        self._ul.pop(ws, None)

    def __len__(self) -> int:
        return len(self._ul)

    async def yubor(self, jadvallar: set[str]) -> None:
        for ws, rol in list(self._ul.items()):
            korinadi = sorted(j for j in jadvallar if rol in JADVAL_ROLLARI.get(j, ()))
            if not korinadi:
                continue
            try:
                await ws.send_json({"tur": "ozgarish", "jadvallar": korinadi})
            except Exception:
                self.ochir(ws)  # uzilgan ulanish

    def rejalashtir(self, jadvallar: set[str]) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        v = loop.create_task(self.yubor(jadvallar))
        self._vazifalar.add(v)  # vazifa tugaguncha xotiradan o'chib ketmasin
        v.add_done_callback(self._vazifalar.discard)


menejer = Ulanishlar()


def _belgila(session: Session, jadval: str) -> None:
    jadval = JADVAL_TAXALLUSI.get(jadval, jadval)
    if jadval in JADVAL_ROLLARI:
        session.info.setdefault(_KALIT, set()).add(jadval)


@event.listens_for(Session, "after_flush")
def _flushdan_keyin(session: Session, flush_context) -> None:
    for obj in (*session.new, *session.deleted):
        if jadval := getattr(obj, "__tablename__", None):
            _belgila(session, jadval)
    for obj in session.dirty:
        jadval = getattr(obj, "__tablename__", None)
        if not jadval or not session.is_modified(obj, include_collections=False):
            continue
        if jadval == "foydalanuvchilar":
            holat = inspect(obj)
            ozgargan = {a.key for a in holat.attrs if a.history.has_changes()}
            if ozgargan <= _LOGIN_MAYDONLARI:
                continue  # har bir loginda "oxirgi kirish vaqti" o'zgaradi: bu signal emas
        _belgila(session, jadval)


@event.listens_for(Session, "do_orm_execute")
def _ommaviy(holat) -> None:
    """update(...)/delete(...) bilan ommaviy o'zgarishlar (masalan, ishbay narx eski yozuvlarga qo'llanganda)."""
    if holat.is_update or holat.is_delete:
        jadval = getattr(holat.statement, "table", None)
        if jadval is not None:
            _belgila(holat.session, jadval.name)


@event.listens_for(Session, "after_commit")
def _commitdan_keyin(session: Session) -> None:
    jadvallar = session.info.pop(_KALIT, None)
    if jadvallar and len(menejer):
        menejer.rejalashtir(jadvallar)


@event.listens_for(Session, "after_rollback")
def _rollbackdan_keyin(session: Session) -> None:
    session.info.pop(_KALIT, None)
