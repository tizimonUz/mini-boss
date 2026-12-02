"""Real-time WebSocket (/ws): ulanish, rollar bo'yicha signal, rollback'da signal yo'qligi, token muddati.

WebSocket uchun Starlette TestClient ishlatiladi (u ilovani o'z event loop'ida ishga tushiradi),
shuning uchun bazaga oid ishlar `c.portal.call(...)` orqali o'sha loop'da bajariladi.
"""
import time
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from sqlalchemy import delete, select
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.database import SessionLocal, engine
from app.database.config import settings
from app.main import app
from app.models import Foydalanuvchi, KirishSessiyasi, Mato, Mijoz, Model
from app.models.enums import Rol
from app.utils.deps import kirish_limiti
from app.utils.security import parol_hash
from tests.yordamchi import tekshir, xulosa

P = "sinov_parol_123"
TEL = {"bos": "+998000000101", "sot": "+998000000102", "bsh": "+998000000103"}


async def tozala():
    async with SessionLocal() as db:
        await db.execute(delete(Model).where(Model.nomi.like("Sinov%")))
        await db.execute(delete(Mato).where(Mato.nomi.like("Sinov%")))
        await db.execute(delete(Mijoz).where(Mijoz.nomi.like("Sinov%")))
        await db.execute(delete(Foydalanuvchi).where(Foydalanuvchi.telefon.like("+998000000%")))
        await db.commit()


async def tayyorla():
    await tozala()
    async with SessionLocal() as db:
        for k, rol in {"bos": Rol.bos, "sot": Rol.sotuvchi, "bsh": Rol.boshqaruvchi}.items():
            db.add(Foydalanuvchi(fio=f"Sinov {k}", telefon=TEL[k], parol_hash=parol_hash(P), rol=rol))
        await db.commit()


async def sessiya_id(tel: str) -> int:
    async with SessionLocal() as db:
        fid = await db.scalar(select(Foydalanuvchi.id).where(Foydalanuvchi.telefon == tel))
        return await db.scalar(select(KirishSessiyasi.id).where(KirishSessiyasi.foydalanuvchi_id == fid)
                               .order_by(KirishSessiyasi.id.desc())), fid


def pingpong(ws) -> bool:
    """Navbatda kutilmagan signal yo'qligini tekshirish: ping yuborib, birinchi kelgan javob pong bo'lishi kerak."""
    ws.send_text("ping")
    return ws.receive_text() == "pong"


def test_realtime():
    with TestClient(app) as c:
        try:
            c.portal.call(tayyorla)
            tok = {}
            for k in TEL:
                if k.startswith("tik"):
                    continue  # tikuvchi ilovaga kirmaydi
                kirish_limiti._urinishlar.clear()
                tok[k] = c.post("/auth/kirish", json={"telefon": TEL[k], "parol": P}).json()["access_token"]
            hb = {"Authorization": f"Bearer {tok['bos']}"}

            print("--- Ulanish ---")
            for nom, yol in [("tokensiz", "/ws"), ("soxta token", "/ws?token=abc.def.ghi")]:
                with pytest.raises(WebSocketDisconnect) as e:
                    with c.websocket_connect(yol) as ws:
                        ws.receive_text()
                tekshir(f"{nom}: ulanish rad etildi (kod {e.value.code})", e.value.code == 4001)

            with c.websocket_connect(f"/ws?token={tok['sot']}") as ws_sot, \
                    c.websocket_connect("/ws", headers={"Authorization": f"Bearer {tok['bsh']}"}) as ws_bsh:
                tekshir("sotuvchi ulandi (?token=)", ws_sot.receive_json() == {"tur": "salom", "rol": "sotuvchi"})
                tekshir("boshqaruvchi ulandi (Authorization sarlavhasi)", ws_bsh.receive_json()["rol"] == "boshqaruvchi")
                tekshir("ping → pong", pingpong(ws_sot))

                print("--- Signal: hamma ko'radigan jadval ---")
                assert c.post("/modellar", json={"nomi": "Sinov RT model"}, headers=hb).status_code == 201
                tekshir("sotuvchiga 'modellar' signali keldi", ws_sot.receive_json() == {"tur": "ozgarish", "jadvallar": ["modellar"]})
                tekshir("boshqaruvchiga ham keldi", ws_bsh.receive_json() == {"tur": "ozgarish", "jadvallar": ["modellar"]})

                print("--- Signal: faqat ruxsati borlarga ---")
                assert c.post("/matolar", json={"nomi": "Sinov RT mato"}, headers=hb).status_code == 201
                tekshir("mato o'zgarishi sotuvchiga bormadi", pingpong(ws_sot))
                tekshir("mato o'zgarishi boshqaruvchiga keldi", ws_bsh.receive_json()["jadvallar"] == ["matolar"])
                assert c.post("/mijozlar", json={"nomi": "Sinov RT do'kon"}, headers={"Authorization": f"Bearer {tok['sot']}"}).status_code == 201
                tekshir("yangi mijoz: sotuvchiga signal", ws_sot.receive_json()["jadvallar"] == ["mijozlar"])
                tekshir("yangi mijoz: boshqaruvchiga ham (u ham sotuvga beradi)", ws_bsh.receive_json()["jadvallar"] == ["mijozlar"])

                print("--- Bekor bo'lgan amal ---")
                assert c.post("/modellar", json={"nomi": "Sinov RT model"}, headers=hb).status_code == 409
                tekshir("409 (rollback) bo'lgan amal haqida signal yo'q", pingpong(ws_sot) and pingpong(ws_bsh))

                print("--- Login signal emas ---")
                kirish_limiti._urinishlar.clear()
                c.post("/auth/kirish", json={"telefon": TEL["bos"], "parol": P})
                tekshir("boshqa birov kirgani (oxirgi_kirish) signal bermadi", pingpong(ws_sot))

            print("--- Token muddati ---")
            sid, fid = c.portal.call(sessiya_id, TEL["sot"])
            qisqa = jwt.encode({"sub": str(fid), "rol": "sotuvchi", "sid": sid, "type": "access",
                                "iat": datetime.now(UTC), "exp": datetime.now(UTC) + timedelta(seconds=2)},
                               settings.SECRET_KEY, algorithm=settings.JWT_ALGORITM)
            with c.websocket_connect(f"/ws?token={qisqa}") as ws:
                ws.receive_json()
                boshi = time.monotonic()
                with pytest.raises(WebSocketDisconnect) as e:
                    while True:
                        ws.receive_text()
                tekshir(f"token eskirganda ulanish yopildi ({time.monotonic() - boshi:.1f} s, kod {e.value.code})", e.value.code == 4001)
        finally:
            c.portal.call(tozala)
            c.portal.call(engine.dispose)
    xulosa()
