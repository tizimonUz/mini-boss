"""Tayyor mahsulot ombori, sotuvchi narxi, mijozlar va sotuv.

Sotuvchi chiqimsiz, to'g'ridan-to'g'ri filial omboridan sotadi (hamma filial mahsulotini). Sotuvda mahsulot
partiyalardan FIFO bo'yicha olinadi; tannarx va foyda faqat boshliqqa ko'rinadi.
"""
from datetime import date

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app import audit
from app.config import now
from app.currency import check_amount, get_rate, round_som
from app.db import get_db
from app.deps import Page, Period, access, not_future
from app.errors import conflict, insufficient, not_found, validation
from app.models import (
    Batch,
    Client,
    Filial,
    Model,
    Sale,
    SaleItem,
    SaleItemLot,
    SellerPrice,
    StageWork,
    StockBalance,
    StockMove,
)
from app.perms import Access, check_owner
from app.phone import clean as clean_phone
from app.schemas import (
    Currency,
    In,
    Money,
    MoneyOut,
    Name,
    Note,
    Out,
    PageOut,
    Phone,
    Qty,
    TkDateTime,
)
from app.services import stock
from app.services.costing import lot_costs, sold_by_batch

router = APIRouter(tags=["Ombor va sotuv"])


# ---------- sxemalar ----------
class StockRow(Out):
    filial_id: int
    model_id: int
    model_name: str
    qty: int


class MoveOut(Out):
    id: int
    filial_id: int | None
    model_id: int
    model_name: str | None = None
    qty_delta: int
    reason: str
    ref_id: int | None
    date: date
    created_by: int | None
    created_at: TkDateTime


class PriceIn(In):
    price: Money
    currency: Currency = "UZS"
    model_config = {"json_schema_extra": {"examples": [{"price": "300000", "currency": "UZS"}]}}


class FilialQty(Out):
    filial_id: int
    qty: int


class SellerStockRow(Out):
    model_id: int
    model_name: str
    thumb_url: str | None
    qty: int = Field(description="Jami (filtr bo'lsa — shu filial omborida)")
    by_filial: list[FilialQty] = Field(description="Qaysi filial omborida nechta")
    price: MoneyOut | None
    currency: str | None


class PriceOut(Out):
    model_id: int
    price: MoneyOut
    currency: str
    updated_by: int | None
    updated_at: TkDateTime


class ClientIn(In):
    full_name: Name
    phone: Phone | None = None
    note: Note | None = None


class ClientPatch(In):
    full_name: Name | None = None
    phone: Phone | None = None
    note: Note | None = None


class ClientOut(Out):
    id: int
    full_name: str
    phone: str | None
    note: str | None
    created_at: TkDateTime


class SaleItemIn(In):
    model_id: int
    qty: Qty
    filial_id: int | None = Field(None, description="Qaysi filial omboridan. Berilmasa — avtomatik "
                                                    "(1-filialdan boshlab, qoldig'i borlaridan)")
    price: Money | None = Field(None, description="Berilmasa sotuvchi narxi olinadi")
    currency: Currency | None = None


class SaleIn(In):
    client_id: int
    date: date
    items: list[SaleItemIn] = Field(min_length=1, max_length=100)
    note: Note | None = None
    model_config = {"json_schema_extra": {"examples": [{
        "client_id": 4, "date": "2026-12-14",
        "items": [{"model_id": 3, "qty": 10, "filial_id": 2},
                  {"model_id": 5, "qty": 2, "price": "7.50", "currency": "USD"}]}]}}


class SaleItemOut(Out):
    id: int
    model_id: int
    model_name: str | None = None
    filial_id: int
    qty: int
    price: MoneyOut
    currency: str
    rate: MoneyOut | None
    rate_is_fallback: bool
    price_uzs: int
    amount_uzs: int
    cost_uzs: int | None = Field(None, description="Tannarx (faqat boshliqqa)")
    profit_uzs: int | None = Field(None, description="Sof foyda = summa − tannarx (faqat boshliqqa)")


class SaleOut(Out):
    id: int
    client_id: int
    client_name: str | None = None
    date: date
    total_uzs: int
    status: str
    note: str | None
    items: list[SaleItemOut]
    cost_uzs: int | None = Field(None, description="Tannarx (faqat boshliqqa)")
    profit_uzs: int | None = Field(None, description="Sof foyda (faqat boshliqqa)")
    created_by: int | None
    created_at: TkDateTime
    cancelled_at: TkDateTime | None


# ---------- yordamchilar ----------
def _names(db: Session, ids: set[int]) -> dict[int, str]:
    if not ids:
        return {}
    return dict(db.execute(select(Model.id, Model.name).where(Model.id.in_(ids))).all())


def _model_exists(db: Session, model_id: int) -> Model:
    m = db.scalar(select(Model).where(Model.id == model_id, Model.deleted_at.is_(None)))
    if m is None:
        raise validation(f"Model topilmadi (id={model_id})", {"field": "model_id"})
    return m


def sales_out(db: Session, sales: list[Sale], show_cost: bool) -> list[SaleOut]:
    names = _names(db, {it.model_id for s in sales for it in s.items})
    clients = dict(db.execute(select(Client.id, Client.full_name)
                              .where(Client.id.in_({s.client_id for s in sales}))).all()) if sales else {}
    costs = lot_costs(db, [it.id for s in sales for it in s.items]) if show_cost else {}
    out = []
    for s in sales:
        items = []
        for it in s.items:
            o = SaleItemOut.model_validate(it)
            o.model_name = names.get(it.model_id)
            if show_cost:
                o.cost_uzs = costs.get(it.id, 0)
                o.profit_uzs = it.amount_uzs - o.cost_uzs
            items.append(o)
        so = SaleOut(id=s.id, client_id=s.client_id, client_name=clients.get(s.client_id), date=s.date,
                     total_uzs=s.total_uzs, status=s.status, note=s.note, items=items, created_by=s.created_by,
                     created_at=s.created_at, cancelled_at=s.cancelled_at)
        if show_cost:
            so.cost_uzs = sum(i.cost_uzs or 0 for i in items)
            so.profit_uzs = s.total_uzs - so.cost_uzs
        out.append(so)
    return out


def batch_available(db: Session, filial_id: int, model_id: int) -> list[tuple[int, int]]:
    """Filial omboridagi shu model partiyalari (eng eskisidan): [(batch_id, qolgan dona)]."""
    produced = db.execute(
        select(StageWork.batch_id, func.sum(StageWork.qty)).join(Batch, Batch.id == StageWork.batch_id)
        .where(Batch.filial_id == filial_id, Batch.model_id == model_id, Batch.deleted_at.is_(None),
               StageWork.stage == "upakovka", StageWork.deleted_at.is_(None))
        .group_by(StageWork.batch_id).order_by(StageWork.batch_id)).all()
    sold = sold_by_batch(db, [b for b, _ in produced])
    return [(b, int(q) - sold.get(b, 0)) for b, q in produced if int(q) - sold.get(b, 0) > 0]


# ---------- tayyor mahsulot ombori ----------
@router.get("/stock", response_model=list[StockRow], summary="Filial omboridagi tayyor mahsulot qoldig'i",
            description="Model bo'yicha, faqat qoldig'i 0 dan katta qatorlar.")
def get_stock(filial_id: int | None = None, model_id: int | None = None, acc: Access = Depends(access("stock")),
              db: Session = Depends(get_db)):
    stmt = select(StockBalance, Model.name).join(Model, Model.id == StockBalance.model_id).where(
        StockBalance.location == "filial", StockBalance.qty > 0)
    filial_id = acc.read_filial(filial_id)
    if filial_id is not None:
        stmt = stmt.where(StockBalance.filial_id == filial_id)
    if model_id:
        stmt = stmt.where(StockBalance.model_id == model_id)
    rows = db.execute(stmt.order_by(StockBalance.filial_id, Model.name)).all()
    return [StockRow(filial_id=b.filial_id, model_id=b.model_id, model_name=name, qty=b.qty) for b, name in rows]


@router.get("/stock/moves", response_model=PageOut[MoveOut], summary="Harakatlar jurnali",
            description="reason: production (upakovka), sale, sale_cancel. Filtr: filial_id, model_id, reason, from, to.")
def stock_moves(
    pg: Page = Depends(), per: Period = Depends(), filial_id: int | None = None, model_id: int | None = None,
    reason: str | None = None, acc: Access = Depends(access("stock")), db: Session = Depends(get_db),
):
    stmt = select(StockMove)
    filial_id = acc.read_filial(filial_id)
    if filial_id is not None:
        stmt = stmt.where(StockMove.filial_id == filial_id)
    if model_id:
        stmt = stmt.where(StockMove.model_id == model_id)
    if reason:
        stmt = stmt.where(StockMove.reason == reason)
    if per.from_:
        stmt = stmt.where(StockMove.date >= per.from_)
    if per.to:
        stmt = stmt.where(StockMove.date <= per.to)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(StockMove.id.desc()).offset(pg.offset).limit(pg.limit)).all()
    names = _names(db, {r.model_id for r in rows})
    items = []
    for r in rows:
        o = MoveOut.model_validate(r)
        o.model_name = names.get(r.model_id)
        items.append(o)
    return PageOut(items=items, total=total)


# ---------- sotuvchi ----------
@router.get("/seller/stock", response_model=list[SellerStockRow], summary="Sotishga bor mahsulot va narxlar",
            description="Hamma filial omboridagi tayyor mahsulot (filial_id — faqat shu filial). Tannarx "
                        "ko'rsatilmaydi.")
def seller_stock(filial_id: int | None = None, _: Access = Depends(access("sales")), db: Session = Depends(get_db)):
    stmt = select(StockBalance).where(StockBalance.location == "filial", StockBalance.qty > 0)
    if filial_id is not None:
        stmt = stmt.where(StockBalance.filial_id == filial_id)
    by_model: dict[int, list[FilialQty]] = {}
    for b in db.scalars(stmt.order_by(StockBalance.filial_id)):
        by_model.setdefault(b.model_id, []).append(FilialQty(filial_id=b.filial_id, qty=b.qty))
    prices = {p.model_id: p for p in db.scalars(select(SellerPrice))}
    ids = set(by_model) | (set(prices) if filial_id is None else set())
    if not ids:
        return []
    models = db.scalars(select(Model).where(Model.id.in_(ids)).order_by(Model.name)).all()
    out = []
    for m in models:
        p = prices.get(m.id)
        parts = by_model.get(m.id, [])
        out.append(SellerStockRow(model_id=m.id, model_name=m.name, thumb_url=m.thumb_url,
                                  qty=sum(x.qty for x in parts), by_filial=parts,
                                  price=p.price if p else None, currency=p.currency if p else None))
    return out


@router.put("/seller/prices/{model_id}", response_model=PriceOut, summary="Sotuv narxini qo'yish: price, currency")
def set_price(model_id: int, data: PriceIn, acc: Access = Depends(access("sales")), db: Session = Depends(get_db)):
    check_amount(data.price, data.currency, "price")
    m = _model_exists(db, model_id)
    p = db.scalar(select(SellerPrice).where(SellerPrice.model_id == model_id).with_for_update())
    before = audit.snap(p) if p else None
    if p is None:
        p = SellerPrice(model_id=model_id, price=data.price, currency=data.currency, updated_by=acc.user.id)
        db.add(p)
    else:
        p.price, p.currency, p.updated_by = data.price, data.currency, acc.user.id
    db.flush()
    audit.log(db, acc.user, "update" if before else "create", "seller_price", p.id,
              f"Narx qo'ydi: {m.name} — {p.price} {p.currency}", before=before, after=audit.snap(p))
    db.commit()
    db.refresh(p)
    return p


# ---------- mijozlar ----------
@router.get("/clients", response_model=PageOut[ClientOut], summary="Mijozlar")
def list_clients(pg: Page = Depends(), q: str | None = Query(None), _: Access = Depends(access("sales")),
                 db: Session = Depends(get_db)):
    stmt = select(Client).where(Client.deleted_at.is_(None))
    if q:
        stmt = stmt.where(or_(Client.full_name.contains(q), Client.phone.contains(q)))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Client.full_name, Client.id).offset(pg.offset).limit(pg.limit)).all()
    return PageOut(items=[ClientOut.model_validate(c) for c in rows], total=total)


@router.post("/clients", response_model=ClientOut, status_code=201, summary="Mijoz qo'shish")
def create_client(data: ClientIn, acc: Access = Depends(access("sales")), db: Session = Depends(get_db)):
    c = Client(full_name=data.full_name, phone=clean_phone(data.phone), note=data.note, created_by=acc.user.id)
    db.add(c)
    db.flush()
    audit.log(db, acc.user, "create", "client", c.id, f"Mijoz qo'shdi: {c.full_name}", after=audit.snap(c))
    db.commit()
    return c


@router.get("/clients/{client_id}", response_model=ClientOut, summary="Mijoz")
def read_client(client_id: int, _: Access = Depends(access("sales")), db: Session = Depends(get_db)):
    c = db.scalar(select(Client).where(Client.id == client_id, Client.deleted_at.is_(None)))
    if c is None:
        raise not_found("Mijoz")
    return c


@router.patch("/clients/{client_id}", response_model=ClientOut, summary="Mijozni tahrirlash")
def patch_client(client_id: int, data: ClientPatch, acc: Access = Depends(access("sales")),
                 db: Session = Depends(get_db)):
    c = db.scalar(select(Client).where(Client.id == client_id, Client.deleted_at.is_(None)).with_for_update())
    if c is None:
        raise not_found("Mijoz")
    fields = data.model_dump(exclude_unset=True)
    if "phone" in fields:
        fields["phone"] = clean_phone(fields["phone"])
    if "full_name" in fields and fields["full_name"] is None:
        raise validation("full_name bo'sh bo'lishi mumkin emas", {"field": "full_name"})
    before = audit.snap(c)
    for k, v in fields.items():
        setattr(c, k, v)
    audit.log(db, acc.user, "update", "client", c.id, f"Mijozni tahrirladi: {c.full_name}", before=before,
              after=audit.snap(c))
    db.commit()
    return c


# ---------- sotuv ----------
@router.get("/sales", response_model=PageOut[SaleOut], summary="Sotuvlar",
            description="Filtr: client_id, status (active/cancelled), model_id, filial_id (shu filial mahsuloti "
                        "bor sotuvlar), from, to. Boshliq uchun tannarx va sof foyda ham qaytadi.")
def list_sales(
    pg: Page = Depends(), per: Period = Depends(), client_id: int | None = None,
    status: str | None = Query(None, pattern="^(active|cancelled)$"), model_id: int | None = None,
    filial_id: int | None = None, acc: Access = Depends(access("sales")), db: Session = Depends(get_db),
):
    stmt = select(Sale).where(Sale.deleted_at.is_(None))
    if client_id:
        stmt = stmt.where(Sale.client_id == client_id)
    if status:
        stmt = stmt.where(Sale.status == status)
    if model_id:
        stmt = stmt.where(Sale.id.in_(select(SaleItem.sale_id).where(SaleItem.model_id == model_id)))
    if filial_id:
        stmt = stmt.where(Sale.id.in_(select(SaleItem.sale_id).where(SaleItem.filial_id == filial_id)))
    if per.from_:
        stmt = stmt.where(Sale.date >= per.from_)
    if per.to:
        stmt = stmt.where(Sale.date <= per.to)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(db.scalars(stmt.order_by(Sale.date.desc(), Sale.id.desc()).offset(pg.offset).limit(pg.limit)))
    return PageOut(items=sales_out(db, rows, acc.user.role == "boss"), total=total)


@router.post("/sales", response_model=SaleOut, status_code=201, summary="Sotuv",
             description="Sotuvchi to'g'ridan-to'g'ri filial omboridan sotadi (hamma filial). Qatorda filial_id "
                         "berilsa — shu filialdan; berilmasa — avtomatik 1-filialdan boshlab. Mahsulot eng eski "
                         "partiyadan olinadi (FIFO). Narxi qo'yilmagan modelni sotib bo'lmaydi (409 PRICE_NOT_SET).")
def create_sale(data: SaleIn, acc: Access = Depends(access("sales")), db: Session = Depends(get_db)):
    not_future(data.date)
    c = db.scalar(select(Client).where(Client.id == data.client_id, Client.deleted_at.is_(None)))
    if c is None:
        raise validation("Mijoz topilmadi", {"field": "client_id"})
    model_ids = {it.model_id for it in data.items}
    prices = {p.model_id: p for p in db.scalars(select(SellerPrice).where(SellerPrice.model_id.in_(model_ids)))}
    names = _names(db, model_ids)
    filials = list(db.scalars(select(Filial.id).order_by(Filial.id)))
    rate_cache: dict[str, object] = {}
    priced = []
    for it in data.items:
        _model_exists(db, it.model_id)
        if it.filial_id is not None and it.filial_id not in filials:
            raise validation("Filial topilmadi", {"field": "filial_id"})
        sp = prices.get(it.model_id)
        if sp is None:
            raise conflict("PRICE_NOT_SET", f"{names.get(it.model_id)} uchun narx qo'yilmagan",
                           {"model_id": it.model_id})
        if (it.price is None) != (it.currency is None):
            raise validation("price va currency birga beriladi", {"field": "items"})
        price, currency = (it.price, it.currency) if it.price is not None else (sp.price, sp.currency)
        check_amount(price, currency, "price")
        if currency == "USD":
            if "usd" not in rate_cache:
                rate_cache["usd"] = get_rate(db, data.date)
            info = rate_cache["usd"]
            rate, fb = info.rate, info.is_fallback  # type: ignore[attr-defined]
            price_uzs = round_som(price * rate)
        else:
            rate, fb, price_uzs = None, False, round_som(price)
        priced.append((it, price, currency, rate, fb, price_uzs))

    # Ombor qoldiqlarini bir xil tartibda qulflaymiz (model, filial) — parallel sotuvlarda deadlock bo'lmasin.
    avail: dict[tuple[int, int], int] = {}
    for mid in sorted(model_ids):
        for fid in filials:
            avail[(mid, fid)] = stock.lock_balance(db, "filial", fid, mid).qty

    lines: list[tuple[SaleItem, int]] = []
    for it, price, currency, rate, fb, price_uzs in priced:
        if it.filial_id is not None:
            have = avail[(it.model_id, it.filial_id)]
            if have < it.qty:
                e = insufficient(have, it.qty, "dona")
                e.message = f"{names.get(it.model_id)} ({it.filial_id}-filial): {e.message}"
                e.details = {**(e.details or {}), "model_id": it.model_id, "filial_id": it.filial_id}
                raise e
            portions = [(it.filial_id, it.qty)]
        else:
            total = sum(avail[(it.model_id, f)] for f in filials)
            if total < it.qty:
                e = insufficient(total, it.qty, "dona")
                e.message = f"{names.get(it.model_id)}: {e.message}"
                e.details = {**(e.details or {}), "model_id": it.model_id}
                raise e
            portions, left = [], it.qty
            for f in filials:
                take = min(left, avail[(it.model_id, f)])
                if take > 0:
                    portions.append((f, take))
                    left -= take
                if left == 0:
                    break
        for fid, q in portions:
            avail[(it.model_id, fid)] -= q
            lines.append((SaleItem(model_id=it.model_id, filial_id=fid, qty=q, price=price, currency=currency,
                                   rate=rate, rate_is_fallback=fb, price_uzs=price_uzs, amount_uzs=price_uzs * q),
                          fid))

    s = Sale(client_id=c.id, date=data.date, total_uzs=sum(x.amount_uzs for x, _ in lines), status="active",
             note=data.note, created_by=acc.user.id)
    db.add(s)
    db.flush()
    for ln, fid in lines:
        ln.sale_id = s.id
        db.add(ln)
        db.flush()  # oldingi qatorlarning partiya yozuvlari ham bazaga tushadi — qayta hisoblanmaydi
        left = ln.qty
        for bid, q in batch_available(db, fid, ln.model_id):
            t = min(left, q)
            db.add(SaleItemLot(sale_item_id=ln.id, batch_id=bid, qty=t))
            left -= t
            if left == 0:
                break
        if left:
            raise conflict("STOCK_MISMATCH", "Ombor qoldig'i partiyalar bilan mos emas, boshliqqa xabar bering",
                           {"model_id": ln.model_id, "filial_id": fid})
        stock.move(db, acc.user, "filial", fid, ln.model_id, -ln.qty, "sale", s.id, data.date)
    db.flush()
    db.refresh(s)
    audit.log(db, acc.user, "create", "sale", s.id, f"Sotuv: {c.full_name} — {audit.som(s.total_uzs)} so'm",
              after=audit.snap(s), filial_id=None)
    db.commit()
    return sales_out(db, [s], acc.user.role == "boss")[0]


@router.get("/sales/{sale_id}", response_model=SaleOut, summary="Sotuv tafsiloti")
def read_sale(sale_id: int, acc: Access = Depends(access("sales")), db: Session = Depends(get_db)):
    s = db.scalar(select(Sale).where(Sale.id == sale_id, Sale.deleted_at.is_(None)))
    if s is None:
        raise not_found("Sotuv")
    return sales_out(db, [s], acc.user.role == "boss")[0]


@router.post("/sales/{sale_id}/cancel", response_model=SaleOut, summary="Sotuvni bekor qilish",
             description="Mahsulot o'sha filial omboriga (o'sha partiyaga) qaytadi; sotuv statistikadan chiqadi.")
def cancel_sale(sale_id: int, acc: Access = Depends(access("sales")), db: Session = Depends(get_db)):
    s = db.scalar(select(Sale).where(Sale.id == sale_id, Sale.deleted_at.is_(None)).with_for_update())
    if s is None:
        raise not_found("Sotuv")
    check_owner(acc.user, s.created_by)
    if s.status == "cancelled":
        raise conflict("ALREADY_CANCELLED", "Sotuv allaqachon bekor qilingan")
    before = audit.snap(s)
    qty: dict[tuple[int, int], int] = {}
    for it in s.items:
        qty[(it.model_id, it.filial_id)] = qty.get((it.model_id, it.filial_id), 0) + it.qty
    for (mid, fid), q in sorted(qty.items()):
        stock.move(db, acc.user, "filial", fid, mid, q, "sale_cancel", s.id, now().date())
    s.status, s.cancelled_at, s.cancelled_by = "cancelled", now(), acc.user.id
    c = db.get(Client, s.client_id)
    audit.log(db, acc.user, "update", "sale", s.id, f"Sotuvni bekor qildi: {c.full_name if c else ''} — "
              f"{audit.som(s.total_uzs)} so'm", before=before, after=audit.snap(s))
    db.commit()
    return sales_out(db, [s], acc.user.role == "boss")[0]
