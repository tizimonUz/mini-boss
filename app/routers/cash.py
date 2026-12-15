"""Kassa: dollar va so'm alohida. Dollarda kirgan pul dollarligicha qoladi; so'mga faqat "Ayirboshlash" yozuvi
bilan o'tadi (va aksincha). Faqat boshliq.

Kirim: sotuv (qaysi valyutada sotilgan bo'lsa). Chiqim: xomashyo, xarajat (qaysi valyutada to'langan bo'lsa),
oylik va avans (so'm). Ayirboshlash: usd_to_uzs — $ kamayadi, so'm ko'payadi; uzs_to_usd — aksincha.
"""
from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit
from app.config import now
from app.currency import round_som
from app.db import get_db
from app.deps import Page, Period, access, not_future
from app.errors import not_found
from app.models import (
    Advance,
    CurrencyExchange,
    Expense,
    RawMaterial,
    SalaryPayment,
    Sale,
    SaleItem,
)
from app.perms import Access
from app.schemas import In, Money, MoneyOut, Note, Out, PageOut, TkDateTime

router = APIRouter(tags=["Kassa: dollar va so'm"])

Rate = Field(gt=0, max_digits=12, decimal_places=2)


class ExchangeIn(In):
    direction: Literal["usd_to_uzs", "uzs_to_usd"] = "usd_to_uzs"
    usd_amount: Money = Field(description="Necha dollar")
    rate: Decimal = Rate
    date: date
    note: Note | None = None
    model_config = {"json_schema_extra": {"examples": [{
        "direction": "usd_to_uzs", "usd_amount": "500", "rate": "12850", "date": "2026-12-16"}]}}


class ExchangeOut(Out):
    id: int
    direction: str
    usd_amount: MoneyOut
    rate: MoneyOut
    uzs_amount: int
    date: date
    note: str | None
    created_by: int | None
    created_at: TkDateTime


class Side(Out):
    sales_in: MoneyOut = Field(description="Sotuvdan kirim")
    exchange_in: MoneyOut = Field(description="Ayirboshlashdan kirim")
    raw_out: MoneyOut = Field(description="Xomashyo uchun")
    expense_out: MoneyOut = Field(description="Xarajatlar")
    wages_out: MoneyOut = Field(description="Oylik va avans (faqat so'mda)")
    exchange_out: MoneyOut = Field(description="Ayirboshlashga berilgan")
    net: MoneyOut = Field(description="Qoldiq o'zgarishi = kirim − chiqim")


class CashOut(Out):
    usd: Side
    uzs: Side
    balance_usd: MoneyOut = Field(description="Hamma vaqt bo'yicha kassa qoldig'i, $")
    balance_uzs: MoneyOut = Field(description="Hamma vaqt bo'yicha kassa qoldig'i, so'm")


def _rng(stmt, col, per: Period | None):
    if per is not None and per.from_:
        stmt = stmt.where(col >= per.from_)
    if per is not None and per.to:
        stmt = stmt.where(col <= per.to)
    return stmt


def _d(v) -> Decimal:
    return Decimal(v or 0)


def _sides(db: Session, per: Period | None) -> tuple[Side, Side]:
    sale = {cur: (_d(usd), _d(uzs)) for cur, usd, uzs in db.execute(_rng(
        select(SaleItem.currency, func.sum(SaleItem.price * SaleItem.qty), func.sum(SaleItem.amount_uzs))
        .join(Sale, Sale.id == SaleItem.sale_id)
        .where(Sale.status == "active", Sale.deleted_at.is_(None)).group_by(SaleItem.currency), Sale.date, per))}
    raw = {cur: (_d(usd), _d(uzs)) for cur, usd, uzs in db.execute(_rng(
        select(RawMaterial.currency, func.sum(RawMaterial.price_per_kg * RawMaterial.weight_kg),
               func.sum(RawMaterial.total_uzs))
        .where(RawMaterial.deleted_at.is_(None)).group_by(RawMaterial.currency), RawMaterial.date, per))}
    exp = {cur: (_d(usd), _d(uzs)) for cur, usd, uzs in db.execute(_rng(
        select(Expense.currency, func.sum(Expense.amount), func.sum(Expense.amount_uzs))
        .where(Expense.deleted_at.is_(None)).group_by(Expense.currency), Expense.date, per))}
    wages = _d(db.scalar(_rng(select(func.sum(Advance.amount_uzs)).where(Advance.deleted_at.is_(None)),
                              Advance.date, per)))
    wages += _d(db.scalar(_rng(select(func.sum(SalaryPayment.amount_uzs)).where(SalaryPayment.deleted_at.is_(None)),
                               SalaryPayment.date, per)))
    ex = {d: (_d(usd), _d(uzs)) for d, usd, uzs in db.execute(_rng(
        select(CurrencyExchange.direction, func.sum(CurrencyExchange.usd_amount),
               func.sum(CurrencyExchange.uzs_amount))
        .where(CurrencyExchange.deleted_at.is_(None)).group_by(CurrencyExchange.direction), CurrencyExchange.date,
        per))}
    z = (Decimal(0), Decimal(0))
    to_uzs, to_usd = ex.get("usd_to_uzs", z), ex.get("uzs_to_usd", z)

    def side(sales_in, exchange_in, raw_out, expense_out, wages_out, exchange_out) -> Side:
        net = sales_in + exchange_in - raw_out - expense_out - wages_out - exchange_out
        return Side(sales_in=sales_in, exchange_in=exchange_in, raw_out=raw_out, expense_out=expense_out,
                    wages_out=wages_out, exchange_out=exchange_out, net=net)

    usd = side(sale.get("USD", z)[0], to_usd[0], raw.get("USD", z)[0], exp.get("USD", z)[0], Decimal(0), to_uzs[0])
    uzs = side(sale.get("UZS", z)[1], to_uzs[1], raw.get("UZS", z)[1], exp.get("UZS", z)[1], wages, to_usd[1])
    return usd, uzs


@router.get("/cash", response_model=CashOut, summary="Kassa: $ va so'm alohida",
            description="Davr (from, to) bo'yicha kirim-chiqim har valyutada alohida; balance_* — hamma vaqt bo'yicha "
                        "qoldiq. Dollar so'mga o'zicha aylantirilmaydi.")
def cash(per: Period = Depends(), _: Access = Depends(access("stats")), db: Session = Depends(get_db)):
    usd, uzs = _sides(db, per)
    all_usd, all_uzs = _sides(db, None)
    return CashOut(usd=usd, uzs=uzs, balance_usd=all_usd.net, balance_uzs=all_uzs.net)


@router.get("/cash/exchanges", response_model=PageOut[ExchangeOut], summary="Ayirboshlashlar")
def list_exchanges(pg: Page = Depends(), per: Period = Depends(), _: Access = Depends(access("stats")),
                   db: Session = Depends(get_db)):
    stmt = _rng(select(CurrencyExchange).where(CurrencyExchange.deleted_at.is_(None)), CurrencyExchange.date, per)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(CurrencyExchange.date.desc(), CurrencyExchange.id.desc())
                      .offset(pg.offset).limit(pg.limit)).all()
    return PageOut(items=rows, total=total)


@router.post("/cash/exchanges", response_model=ExchangeOut, status_code=201, summary="Valyuta ayirboshlash",
             description="usd_amount × rate = so'm (yaxlitlanadi).")
def create_exchange(data: ExchangeIn, acc: Access = Depends(access("stats")), db: Session = Depends(get_db)):
    not_future(data.date)
    x = CurrencyExchange(direction=data.direction, usd_amount=data.usd_amount, rate=data.rate,
                         uzs_amount=round_som(data.usd_amount * data.rate), date=data.date, note=data.note,
                         created_by=acc.user.id)
    db.add(x)
    db.flush()
    what = "Dollar → so'm" if data.direction == "usd_to_uzs" else "So'm → dollar"
    audit.log(db, acc.user, "create", "exchange", x.id, f"{what}: {x.usd_amount} $ × {x.rate} = "
              f"{audit.som(x.uzs_amount)} so'm", after=audit.snap(x))
    db.commit()
    db.refresh(x)
    return x


@router.delete("/cash/exchanges/{xid}", summary="Ayirboshlashni o'chirish")
def delete_exchange(xid: int, acc: Access = Depends(access("stats")), db: Session = Depends(get_db)):
    x = db.scalar(select(CurrencyExchange).where(CurrencyExchange.id == xid, CurrencyExchange.deleted_at.is_(None)))
    if x is None:
        raise not_found("Ayirboshlash")
    before = audit.snap(x)
    x.deleted_at = now()
    audit.log(db, acc.user, "delete", "exchange", x.id, f"Ayirboshlashni o'chirdi: {x.usd_amount} $",
              before=before)
    db.commit()
    return {"ok": True}
