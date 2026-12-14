from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings

# READ COMMITTED: qulflangan qatorni o'qigandan keyingi oddiy SELECT'lar ham eng so'nggi holatni ko'radi.
engine = create_engine(
    settings.db_url,
    pool_pre_ping=True,
    pool_recycle=1800,
    pool_size=10,
    max_overflow=20,
    isolation_level="READ COMMITTED",
)
SessionLocal = sessionmaker(engine, expire_on_commit=False, autoflush=False)


class Base(DeclarativeBase):
    pass


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
