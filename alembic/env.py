from logging.config import fileConfig

from sqlalchemy import create_engine, pool

from alembic import context
from app.database.config import DB_INIT_COMMAND, settings
from app.database.connection import Base
import app.models  # noqa: F401  (barcha modellar ro'yxatga tushishi uchun)

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Bazaga ulanmasdan SQL skript chiqarish: alembic upgrade head --sql"""
    context.configure(
        url=settings.MIGRATSIYA_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(
        settings.MIGRATSIYA_URL,
        poolclass=pool.NullPool,
        connect_args={"init_command": DB_INIT_COMMAND},
    )
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,             # ustun turi o'zgarsa ham sezadi
            compare_server_default=True,   # DEFAULT qiymat o'zgarsa ham sezadi
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
