import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import engine, get_db
from app.database.config import settings
from app.routers import (
    audit,
    auth,
    bolimlar,
    buyurtmalar,
    foydalanuvchilar,
    hisobotlar,
    ish_yozuvlari,
    malumotnomalar,
    ombor,
    oylik,
    rasmlar,
    sotuvlar,
    sync,
)
from app.services.tozalash import tozalovchi
from app.utils import himoya

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def hayot_sikli(app: FastAPI):
    """Server ishga tushganda fon tozalovchisini yoqadi, to'xtaganda hamma narsani tartib bilan yopadi."""
    vazifa = asyncio.create_task(tozalovchi())
    yield
    vazifa.cancel()
    with suppress(asyncio.CancelledError):
        await vazifa
    await engine.dispose()


# Swagger (/docs) faqat DEBUG rejimida ochiq. Serverda API tuzilishi begonalarga ko'rinmaydi
app = FastAPI(
    title="Tizimon Backend · mini BOSS",
    docs_url="/docs" if settings.DEBUG else None,
    redoc_url=None,
    openapi_url="/openapi.json" if settings.DEBUG else None,
    lifespan=hayot_sikli,
)
himoya.ornat(app)

app.include_router(auth.router)
app.include_router(foydalanuvchilar.router)
app.include_router(bolimlar.router)
app.include_router(malumotnomalar.router)
app.include_router(sotuvlar.router)
app.include_router(ish_yozuvlari.router)
app.include_router(oylik.router)
app.include_router(oylik.men_router)
app.include_router(ombor.router)
app.include_router(buyurtmalar.router)
app.include_router(audit.router)
app.include_router(hisobotlar.router)
app.include_router(rasmlar.router)
app.include_router(sync.router)


@app.get("/health", tags=["Tizim"])
async def health(db: AsyncSession = Depends(get_db)):
    """Server va baza ishlayaptimi (monitoring uchun). Ichki ma'lumot bermaydi."""
    await db.execute(text("SELECT 1"))
    return {"status": "ok"}
