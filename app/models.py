"""Baza jadvallari (26 ta). Biznes yozuvlari yumshoq o'chiriladi (deleted_at)."""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import MEDIUMTEXT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.config import now
from app.db import Base

STAGES = ["bichuv", "overlok", "tikuv", "raspa", "chistka", "piston", "dazmol", "upakovka"]
STAGE_NAMES = {
    "bichuv": "Bichuv", "overlok": "Overlok", "tikuv": "Tikuv", "raspa": "Raspa", "chistka": "Chistka",
    "piston": "Piston", "dazmol": "Dazmol", "upakovka": "Upakovka",
}
ALWAYS_ON = {"bichuv", "upakovka"}
ROLES = ["boss", "head_manager", "assistant_manager", "storekeeper", "seller"]
ROLE_NAMES = {
    "boss": "Boshliq", "head_manager": "Bosh manager", "assistant_manager": "Yordamchi manager",
    "storekeeper": "Omborchi", "seller": "Sotuvchi",
}
CURRENCIES = ["UZS", "USD"]

KG = Numeric(12, 3)
USD = Numeric(14, 2)
RATE = Numeric(12, 2)


class Timestamps:
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now, nullable=False)


class Business(Timestamps):
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Filial(Base, Timestamps):
    __tablename__ = "filials"
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    is_main: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class User(Base, Timestamps):
    __tablename__ = "users"
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(30))
    login: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(100), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    filial_id: Mapped[int | None] = mapped_column(ForeignKey("filials.id"))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    blocked_until: Mapped[datetime | None] = mapped_column(DateTime)
    token_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_by: Mapped[int | None] = mapped_column(Integer)


class Worker(Base, Timestamps):
    __tablename__ = "workers"
    filial_id: Mapped[int] = mapped_column(ForeignKey("filials.id"), nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(30))
    position: Mapped[str] = mapped_column(String(20), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    hired_at: Mapped[date | None] = mapped_column(Date)
    fired_at: Mapped[date | None] = mapped_column(Date)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class CurrencyRate(Base):
    __tablename__ = "currency_rates"
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    usd_uzs: Mapped[Decimal] = mapped_column(RATE, nullable=False)
    source: Mapped[str] = mapped_column(String(50), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=now, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now, nullable=False)


class RawMaterial(Base, Business):
    __tablename__ = "raw_materials"
    filial_id: Mapped[int] = mapped_column(ForeignKey("filials.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    color: Mapped[str | None] = mapped_column(String(50))
    weight_kg: Mapped[Decimal] = mapped_column(KG, nullable=False)
    remaining_kg: Mapped[Decimal] = mapped_column(KG, nullable=False)
    price_per_kg: Mapped[Decimal] = mapped_column(USD, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    rate: Mapped[Decimal | None] = mapped_column(RATE)
    rate_is_fallback: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    total_uzs: Mapped[int] = mapped_column(BigInteger, nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    note: Mapped[str | None] = mapped_column(String(500))


class Expense(Base, Business):
    __tablename__ = "expenses"
    filial_id: Mapped[int] = mapped_column(ForeignKey("filials.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    amount: Mapped[Decimal] = mapped_column(USD, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    rate: Mapped[Decimal | None] = mapped_column(RATE)
    rate_is_fallback: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    amount_uzs: Mapped[int] = mapped_column(BigInteger, nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    note: Mapped[str | None] = mapped_column(String(500))


class Model(Base, Business):
    __tablename__ = "models"
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    photo_url: Mapped[str | None] = mapped_column(String(255))
    thumb_url: Mapped[str | None] = mapped_column(String(255))
    color: Mapped[str | None] = mapped_column(String(50))
    dtf_price_uzs: Mapped[int | None] = mapped_column(BigInteger)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    parts: Mapped[list["ModelPart"]] = relationship(
        order_by="ModelPart.sort", cascade="all, delete-orphan", lazy="selectin")
    stages: Mapped[list["ModelStage"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class ModelPart(Base, Timestamps):
    __tablename__ = "model_parts"
    model_id: Mapped[int] = mapped_column(ForeignKey("models.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    sort: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class ModelStage(Base, Timestamps):
    __tablename__ = "model_stages"
    __table_args__ = (UniqueConstraint("model_id", "stage", name="uq_model_stage"),)
    model_id: Mapped[int] = mapped_column(ForeignKey("models.id", ondelete="CASCADE"), nullable=False)
    stage: Mapped[str] = mapped_column(String(20), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    price_uzs: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    extra_uzs: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0", nullable=False)


class Batch(Base, Business):
    __tablename__ = "batches"
    __table_args__ = (UniqueConstraint("filial_id", "seq", name="uq_batch_seq"),)
    code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    filial_id: Mapped[int] = mapped_column(ForeignKey("filials.id"), nullable=False, index=True)
    model_id: Mapped[int | None] = mapped_column(ForeignKey("models.id"), index=True)
    # Mato berilgan bichuvchi (hodim orqali ish berishda). NULL — eski yozuv.
    worker_id: Mapped[int | None] = mapped_column(ForeignKey("workers.id"), index=True)
    # Bichuvchi ishni jarayonga o'tkazgan sana (NULL — hali berilgan holatda).
    started_on: Mapped[date | None] = mapped_column(Date)
    cut_qty: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10), default="open", nullable=False)
    note: Mapped[str | None] = mapped_column(String(500))
    overhead_uzs: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0", nullable=False)
    materials: Mapped[list["BatchMaterial"]] = relationship(lazy="selectin")


class BatchMaterial(Base, Timestamps):
    __tablename__ = "batch_materials"
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id"), nullable=False, index=True)
    raw_material_id: Mapped[int] = mapped_column(ForeignKey("raw_materials.id"), nullable=False, index=True)
    kg: Mapped[Decimal] = mapped_column(KG, nullable=False)


class StageWork(Base, Business):
    __tablename__ = "stage_works"
    __table_args__ = (Index("ix_stage_works_batch_stage", "batch_id", "stage"),
                      Index("ix_stage_works_worker_date", "worker_id", "date"))
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id"), nullable=False)
    stage: Mapped[str] = mapped_column(String(20), nullable=False)
    worker_id: Mapped[int] = mapped_column(ForeignKey("workers.id"), nullable=False)
    # Topshirilgan keyingi bo'lim. NULL — eski yozuv (modeldagi tartib bo'yicha keyingisi); upakovkada doim NULL.
    next_stage: Mapped[str | None] = mapped_column(String(20))
    qty: Mapped[int] = mapped_column(Integer, nullable=False)
    rate_uzs: Mapped[int] = mapped_column(BigInteger, nullable=False)
    amount_uzs: Mapped[int] = mapped_column(BigInteger, nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False, index=True)


class StageTake(Base, Business):
    """Hodimga ish: kind='give' — hodimga berildi (bo'limdagi kutayotgandan oldi), kind='start' — hodim berilgan
    ishni jarayonga o'tkazdi. Hodimdagi ish = berilgan − bajargan; shundan jarayonda = boshlagan − bajargan."""
    __tablename__ = "stage_takes"
    __table_args__ = (Index("ix_stage_takes_batch_stage", "batch_id", "stage"),)
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id"), nullable=False)
    stage: Mapped[str] = mapped_column(String(20), nullable=False)
    worker_id: Mapped[int] = mapped_column(ForeignKey("workers.id"), nullable=False)
    qty: Mapped[int] = mapped_column(Integer, nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(10), default="give", server_default="give", nullable=False)


class StageDefect(Base, Business):
    __tablename__ = "stage_defects"
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id"), nullable=False, index=True)
    stage: Mapped[str] = mapped_column(String(20), nullable=False)
    qty: Mapped[int] = mapped_column(Integer, nullable=False)
    note: Mapped[str | None] = mapped_column(String(500))
    date: Mapped[date] = mapped_column(Date, nullable=False, index=True)


class StockBalance(Base, Timestamps):
    """Filial omboridagi tayyor mahsulot qoldig'i (location = "filial", loc_key = "F<filial_id>").
    Sotuvchi shu ombordan to'g'ridan-to'g'ri sotadi."""
    __tablename__ = "stock_balances"
    __table_args__ = (UniqueConstraint("loc_key", "model_id", name="uq_stock_loc_model"),)
    location: Mapped[str] = mapped_column(String(10), nullable=False)
    filial_id: Mapped[int | None] = mapped_column(ForeignKey("filials.id"))
    loc_key: Mapped[str] = mapped_column(String(10), nullable=False)
    # location = "seller": omborchi sotuvchiga bergan, hali sotilmagan mahsulot (loc_key = "S<filial>U<user>").
    seller_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    model_id: Mapped[int] = mapped_column(ForeignKey("models.id"), nullable=False)
    qty: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class StockMove(Base, Timestamps):
    __tablename__ = "stock_moves"
    __table_args__ = (Index("ix_stock_moves_loc", "location", "filial_id", "model_id"),)
    location: Mapped[str] = mapped_column(String(10), nullable=False)
    filial_id: Mapped[int | None] = mapped_column(ForeignKey("filials.id"))
    seller_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    model_id: Mapped[int] = mapped_column(ForeignKey("models.id"), nullable=False)
    qty_delta: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(String(20), nullable=False)
    ref_id: Mapped[int | None] = mapped_column(Integer)
    date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class SellerPrice(Base, Timestamps):
    __tablename__ = "seller_prices"
    model_id: Mapped[int] = mapped_column(ForeignKey("models.id"), unique=True, nullable=False)
    price: Mapped[Decimal] = mapped_column(USD, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class Client(Base, Business):
    __tablename__ = "clients"
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(30))
    note: Mapped[str | None] = mapped_column(String(500))


class Sale(Base, Business):
    __tablename__ = "sales"
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), nullable=False, index=True)
    date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    total_uzs: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="active", nullable=False)
    note: Mapped[str | None] = mapped_column(String(500))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime)
    cancelled_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    items: Mapped[list["SaleItem"]] = relationship(lazy="selectin")


class SaleItem(Base, Timestamps):
    __tablename__ = "sale_items"
    sale_id: Mapped[int] = mapped_column(ForeignKey("sales.id"), nullable=False, index=True)
    model_id: Mapped[int] = mapped_column(ForeignKey("models.id"), nullable=False, index=True)
    filial_id: Mapped[int] = mapped_column(ForeignKey("filials.id"), nullable=False, index=True)
    # Sotuvchining o'zidagi (omborchi bergan) mahsulotdan sotilgan bo'lsa — o'sha sotuvchi; NULL — to'g'ri ombordan.
    seller_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    qty: Mapped[int] = mapped_column(Integer, nullable=False)
    price: Mapped[Decimal] = mapped_column(USD, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    rate: Mapped[Decimal | None] = mapped_column(RATE)
    rate_is_fallback: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    price_uzs: Mapped[int] = mapped_column(BigInteger, nullable=False)
    amount_uzs: Mapped[int] = mapped_column(BigInteger, nullable=False)


class SaleItemLot(Base, Timestamps):
    """Sotuv qatori qaysi partiya(lar)dan olingani (FIFO) — tannarx va foyda shu bo'yicha hisoblanadi."""
    __tablename__ = "sale_item_lots"
    sale_item_id: Mapped[int] = mapped_column(ForeignKey("sale_items.id"), nullable=False, index=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id"), nullable=False, index=True)
    qty: Mapped[int] = mapped_column(Integer, nullable=False)


class Advance(Base, Business):
    __tablename__ = "advances"
    worker_id: Mapped[int] = mapped_column(ForeignKey("workers.id"), nullable=False, index=True)
    amount_uzs: Mapped[int] = mapped_column(BigInteger, nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    note: Mapped[str | None] = mapped_column(String(500))


class SalaryPayment(Base, Business):
    __tablename__ = "salary_payments"
    worker_id: Mapped[int] = mapped_column(ForeignKey("workers.id"), nullable=False, index=True)
    period: Mapped[str] = mapped_column(String(7), nullable=False)
    amount_uzs: Mapped[int] = mapped_column(BigInteger, nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    note: Mapped[str | None] = mapped_column(String(500))


class CurrencyExchange(Base, Business):
    """Valyuta ayirboshlash: dollar so'mga (usd_to_uzs) yoki so'm dollarga (uzs_to_usd). Kassa $ va so'mda
    alohida yuritiladi; dollar o'zicha so'mga aylanmaydi — faqat shu yozuv bilan."""
    __tablename__ = "currency_exchanges"
    direction: Mapped[str] = mapped_column(String(12), nullable=False)
    usd_amount: Mapped[Decimal] = mapped_column(USD, nullable=False)
    rate: Mapped[Decimal] = mapped_column(RATE, nullable=False)
    uzs_amount: Mapped[int] = mapped_column(BigInteger, nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    note: Mapped[str | None] = mapped_column(String(500))


class ActivityLog(Base):
    """Faoliyat lentasi. Hech qachon o'chirilmaydi va tahrirlanmaydi."""
    __tablename__ = "activity_log"
    __table_args__ = (Index("ix_activity_at", "at"), Index("ix_activity_filial", "filial_id", "at"))
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    role: Mapped[str | None] = mapped_column(String(20))
    filial_id: Mapped[int | None] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(20), nullable=False)
    entity: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[int | None] = mapped_column(Integer)
    before: Mapped[dict | None] = mapped_column(JSON)
    after: Mapped[dict | None] = mapped_column(JSON)
    text: Mapped[str] = mapped_column(String(500), nullable=False)
    at: Mapped[datetime] = mapped_column(DateTime, default=now, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, nullable=False)


class IdempotencyKey(Base, Timestamps):
    __tablename__ = "idempotency_keys"
    __table_args__ = (UniqueConstraint("key", "user_key", name="uq_idem_key_user"),)
    key: Mapped[str] = mapped_column(String(64), nullable=False)
    user_id: Mapped[int | None] = mapped_column(Integer)
    user_key: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    method_path: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[int | None] = mapped_column(Integer)
    content_type: Mapped[str | None] = mapped_column(String(100))
    response: Mapped[str | None] = mapped_column(Text().with_variant(MEDIUMTEXT(), "mysql"))


class RefreshToken(Base, Timestamps):
    __tablename__ = "refresh_tokens"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime)
