from collections.abc import AsyncGenerator

from sqlalchemy import MetaData
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.database.config import DB_INIT_COMMAND, settings

engine = create_async_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,   # uzilib qolgan ulanishlarni avtomatik tekshiradi
    pool_recycle=3600,    # MySQL wait_timeout muammosidan saqlaydi
    connect_args={"init_command": DB_INIT_COMMAND},
    # READ COMMITTED: har bir so'rov eng so'nggi saqlangan ma'lumotni ko'radi.
    # MySQL'ning standart REPEATABLE READ rejimida qulfni kutib olgan tranzaksiya ham qoldiqni eski holatda
    # ko'rardi va bir vaqtdagi ikki sotuv omborni manfiyga tushirib yuborardi (sinovda aniqlangan).
    isolation_level="READ COMMITTED",
    echo=False,
)

SessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    autoflush=False,
    expire_on_commit=False,  # commit'dan keyin obyektni o'qisa bo'ladi (async'da muhim)
)

# Indeks va cheklovlarga bir xil nom beriladi, Alembic migratsiyalari barqaror bo'ladi
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency: har bir so'rov uchun alohida sessiya."""
    async with SessionLocal() as db:
        yield db
