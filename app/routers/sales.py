"""Tayyor mahsulot ombori, sotuvchiga chiqarish, sotuvchi narxi, mijozlar va sotuv."""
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
from app.errors import conflict, forbidden, insufficient, not_found, validation
from app.models import (
    Client,
    Filial,
    Issue,
    IssueItem,
    Model,
    Sale,
    SaleItem,
    SellerPrice,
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

router = APIRouter(tags=["Ombor va sotuv"])


# ---------- sxemalar ----------
class StockRow(Out):
    location: str
    filial_id: int | None
    model_id: int
    model_name: str
    qty: int


class MoveOut(Out):
    id: int
    location: str
    filial_id: int | None
    model_id: int
    model_name: str | None = None
    qty_delta: int
    reason: str
    ref_id: int | None
    date: date
    created_by: int | None
    created_at: TkDateTime


class ItemIn(In):
    model_id: int
    qty: Qty


class IssueIn(In):
    filial_id: int
    date: date
    items: list[ItemIn] = Field(min_length=1, max_length=100)
    note: Note | None = None
    model_config = {"json_schema_extra": {"examples": [{
        "filial_id": 2, "date": "2026-12-14", "items": [{"model_id": 3, "qty": 40}], "note": "Bozorga"}]}}


class IssueItemOut(Out):
    model_id: int
    model_name: str | None = None
    qty: int


class IssueOut(Out):
    id: int
    filial_id: int
    date: date
    note: str | None
    items: list[IssueItemOut]
    total_qty: int
    created_by: int | None
    created_at: TkDateTime


class PriceIn(In):
    price: Money
    currency: Currency = "UZS"
    model_config = {"json_schema_extra": {"examples": [{"price": "85000", "currency": "UZS"}]}}


class FilialQty(Out):
    filial_id: int
    qty: int


class SellerStockRow(Out):
    model_id: int
    model_name: str
    thumb_url: str | None
    qty: int = Field(description="Jami (filtr bo'lsa — shu filialdan kelgani)")
    by_filial: list[FilialQty] = Field(description="Qaysi filialdan nechta")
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
    filial_id: int | None = Field(None, description="Qaysi filial mahsuloti. Berilmasa — avtomatik "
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


class SaleOut(Out):
    id: int
    client_id: int
    client_name: str | None = None
    date: date
    total_uzs: int
    status: str
    note: str | None
    items: list[SaleItemOut]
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


def _merge(items) -> dict[int, int]:
    out: dict[int, int] = {}
    for it in items:
        out[it.model_id] = out.get(it.model_id, 0) + it.qty
    return out


def _issue_out(db: Session, i: Issue) -> IssueOut:
    names = _names(db, {it.model_id for it in i.items})
    return IssueOut(id=i.id, filial_id=i.filial_id, date=i.date, note=i.note, created_by=i.created_by,
                    created_at=i.created_at, total_qty=sum(it.qty for it in i.items),
                    items=[IssueItemOut(model_id=it.model_id, model_name=names.get(it.model_id), qty=it.qty)
                           for it in i.items])


def _sale_out(db: Session, s: Sale) -> SaleOut:
    names = _names(db, {it.model_id for it in s.items})
    c = db.get(Client, s.client_id)
    items = []
    for it in s.items:
        o = SaleItemOut.model_validate(it)
        o.model_name = names.get(it.model_id)
        items.append(o)
    return SaleOut(id=s.id, client_id=s.client_id, client_name=c.full_name if c else None, date=s.date,
                   total_uzs=s.total_uzs, status=s.status, note=s.note, items=items, created_by=s.created_by,
                   created_at=s.created_at, cancelled_at=s.cancelled_at)


# ---------- tayyor mahsulot ombori ----------
@router.get("/stock", response_model=list[StockRow], summary="Model bo'yicha tayyor mahsulot qoldig'i",
            description="location=filial (filial ombori) yoki location=seller (sotuvchi zaxirasi, filial_id — qaysi "
                        "filialdan kelgani). Faqat qoldig'i 0 dan katta qatorlar.")
def get_stock(location: str = Query("filial", pattern="^(filial|seller)$"), filial_id: int | None = None,
              model_id: int | None = None, acc: Access = Depends(access("stock")), db: Session = Depends(get_db)):
    if location == "seller" and acc.user.role != "boss":
        raise forbidden("Sotuvchi zaxirasi: GET /seller/stock")
    stmt = select(StockBalance, Model.name).join(Model, Model.id == StockBalance.model_id).where(
        StockBalance.location == location, StockBalance.qty > 0)
    filial_id = acc.read_filial(filial_id)
    if filial_id is not None:
        stmt = stmt.where(StockBalance.filial_id == filial_id)
    if model_id:
        stmt = stmt.where(StockBalance.model_id == model_id)
    rows = db.execute(stmt.order_by(StockBalance.filial_id, Model.name)).all()
    return [StockRow(location=b.location, filial_id=b.filial_id, model_id=b.model_id, model_name=name, qty=b.qty)
            for b, name in rows]


@router.get("/stock/moves", response_model=PageOut[MoveOut], summary="Harakatlar jurnali",
            description="reason: production, issue, issue_cancel, sale, sale_cancel. Filtr: location, filial_id, "
                        "model_id, reason, from, to.")
def stock_moves(
    pg: Page = Depends(), per: Period = Depends(), location: str | None = Query(None, pattern="^(filial|seller)$"),
    filial_id: int | None = None, model_id: int | None = None, reason: str | None = None,
    user_acc: Access = Depends(access("stock")), db: Session = Depends(get_db),
):
    stmt = select(StockMove)
    if user_acc.user.role != "boss":
        location = "filial"
    if location:
        stmt = stmt.where(StockMove.location == location)
    filial_id = user_acc.read_filial(filial_id)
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


# ---------- sotuvchiga chiqarish ----------
@router.get("/issues", response_model=PageOut[IssueOut], summary="Sotuvchiga chiqimlar")
def list_issues(pg: Page = Depends(), per: Period = Depends(), filial_id: int | None = None,
                acc: Access = Depends(access("issues")), db: Session = Depends(get_db)):
    filial_id = acc.read_filial(filial_id)
    stmt = select(Issue).where(Issue.deleted_at.is_(None))
    if filial_id is not None:
        stmt = stmt.where(Issue.filial_id == filial_id)
    if per.from_:
        stmt = stmt.where(Issue.date >= per.from_)
    if per.to:
        stmt = stmt.where(Issue.date <= per.to)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Issue.date.desc(), Issue.id.desc()).offset(pg.offset).limit(pg.limit)).all()
    return PageOut(items=[_issue_out(db, i) for i in rows], total=total)


@router.post("/issues", response_model=IssueOut, status_code=201, summary="Sotuvchiga chiqim",
             description="Filial ombori kamayadi, sotuvchi zaxirasi ko'payadi. Yetmasa — 409 INSUFFICIENT_STOCK. "
                         "1-filialda omborchi, 2- va 3-filialda yordamchi manager (va boshliq).")
def create_issue(data: IssueIn, acc: Access = Depends(access("issues")), db: Session = Depends(get_db)):
    acc.check_write(data.filial_id)
    if db.get(Filial, data.filial_id) is None:
        raise validation("Filial topilmadi", {"field": "filial_id"})
    not_future(data.date)
    need = _merge(data.items)
    for mid in need:
        _model_exists(db, mid)
    i = Issue(filial_id=data.filial_id, date=data.date, note=data.note, created_by=acc.user.id)
    db.add(i)
    db.flush()
    names = _names(db, set(need))
    for mid, qty in sorted(need.items()):
        try:
            stock.move(db, acc.user, "filial", data.filial_id, mid, -qty, "issue", i.id, data.date)
        except Exception as e:
            if getattr(e, "code", None) == "INSUFFICIENT_STOCK":
                e.message = f"{names.get(mid)}: {e.message}"  # type: ignore[attr-defined]
                e.details = {**(e.details or {}), "model_id": mid}  # type: ignore[attr-defined]
            raise
        stock.move(db, acc.user, "seller", data.filial_id, mid, qty, "issue", i.id, data.date)
        db.add(IssueItem(issue_id=i.id, model_id=mid, qty=qty))
    db.flush()
    db.refresh(i)
    text = ", ".join(f"{names.get(m)} {q} dona" for m, q in sorted(need.items()))
    audit.log(db, acc.user, "create", "issue", i.id, f"Sotuvchiga chiqardi: {text}",
              after=audit.snap(i, {"items": {str(k): v for k, v in need.items()}}), filial_id=i.filial_id)
    db.commit()
    return _issue_out(db, i)


@router.get("/issues/{issue_id}", response_model=IssueOut, summary="Chiqim")
def read_issue(issue_id: int, acc: Access = Depends(access("issues")), db: Session = Depends(get_db)):
    i = db.scalar(select(Issue).where(Issue.id == issue_id, Issue.deleted_at.is_(None)))
    if i is None:
        raise not_found("Chiqim")
    acc.check_read(i.filial_id)
    return _issue_out(db, i)


@router.delete("/issues/{issue_id}", summary="Chiqimni bekor qilish",
               description="Sotuvchi zaxirasi yetsa — mahsulot filial omboriga qaytadi.")
def delete_issue(issue_id: int, acc: Access = Depends(access("issues")), db: Session = Depends(get_db)):
    i = db.scalar(select(Issue).where(Issue.id == issue_id, Issue.deleted_at.is_(None)).with_for_update())
    if i is None:
        raise not_found("Chiqim")
    acc.check_write(i.filial_id)
    check_owner(acc.user, i.created_by)
    before = audit.snap(i)
    today_ = now().date()
    for it in sorted(i.items, key=lambda x: x.model_id):
        stock.move(db, acc.user, "seller", i.filial_id, it.model_id, -it.qty, "issue_cancel", i.id, today_)
        stock.move(db, acc.user, "filial", i.filial_id, it.model_id, it.qty, "issue_cancel", i.id, today_)
    i.deleted_at = now()
    audit.log(db, acc.user, "delete", "issue", i.id, f"Sotuvchiga chiqimni bekor qildi (#{i.id})", before=before,
              filial_id=i.filial_id)
    db.commit()
    return {"ok": True}


# ---------- sotuvchi ----------
@router.get("/seller/stock", response_model=list[SellerStockRow], summary="Sotuvchi zaxirasi va narxlari",
            description="Zaxirasi bor yoki narxi qo'yilgan modellar. filial_id — faqat shu filialdan kelgan mahsulot.")
def seller_stock(filial_id: int | None = None, _: Access = Depends(access("sales")), db: Session = Depends(get_db)):
    stmt = select(StockBalance).where(StockBalance.location == "seller", StockBalance.qty > 0)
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


@router.put("/seller/prices/{model_id}", response_model=PriceOut, summary="Narx qo'yish: price, currency")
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
                        "bor sotuvlar), from, to.")
def list_sales(
    pg: Page = Depends(), per: Period = Depends(), client_id: int | None = None,
    status: str | None = Query(None, pattern="^(active|cancelled)$"), model_id: int | None = None,
    filial_id: int | None = None,
    _: Access = Depends(access("sales")), db: Session = Depends(get_db),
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
    rows = db.scalars(stmt.order_by(Sale.date.desc(), Sale.id.desc()).offset(pg.offset).limit(pg.limit)).all()
    return PageOut(items=[_sale_out(db, s) for s in rows], total=total)


@router.post("/sales", response_model=SaleOut, status_code=201, summary="Sotuv",
             description="Sotuvchi o'z zaxirasidan sotadi (hamma filial mahsuloti). Qatorda filial_id berilsa — shu "
                         "filialdan; berilmasa — avtomatik 1-filialdan boshlab. Narxi qo'yilmagan modelni sotib "
                         "bo'lmaydi (409 PRICE_NOT_SET). Narx berilmasa sotuvchi narxi olinadi; USD bo'lsa sotuv "
                         "sanasi kursi.")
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

    # Qoldiqlarni bir xil tartibda qulflaymiz (model, filial) — parallel sotuvlarda deadlock bo'lmasin.
    avail: dict[tuple[int, int], int] = {}
    for mid in sorted(model_ids):
        for fid in filials:
            avail[(mid, fid)] = stock.lock_balance(db, "seller", fid, mid).qty

    lines: list[SaleItem] = []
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
            lines.append(SaleItem(model_id=it.model_id, filial_id=fid, qty=q, price=price, currency=currency,
                                  rate=rate, rate_is_fallback=fb, price_uzs=price_uzs, amount_uzs=price_uzs * q))

    s = Sale(client_id=c.id, date=data.date, total_uzs=sum(x.amount_uzs for x in lines), status="active",
             note=data.note, created_by=acc.user.id)
    db.add(s)
    db.flush()
    for ln in lines:
        stock.move(db, acc.user, "seller", ln.filial_id, ln.model_id, -ln.qty, "sale", s.id, data.date)
        ln.sale_id = s.id
        db.add(ln)
    db.flush()
    db.refresh(s)
    audit.log(db, acc.user, "create", "sale", s.id, f"Sotuv: {c.full_name} — {audit.som(s.total_uzs)} so'm",
              after=audit.snap(s), filial_id=None)
    db.commit()
    return _sale_out(db, s)


@router.get("/sales/{sale_id}", response_model=SaleOut, summary="Sotuv tafsiloti")
def read_sale(sale_id: int, _: Access = Depends(access("sales")), db: Session = Depends(get_db)):
    s = db.scalar(select(Sale).where(Sale.id == sale_id, Sale.deleted_at.is_(None)))
    if s is None:
        raise not_found("Sotuv")
    return _sale_out(db, s)


@router.post("/sales/{sale_id}/cancel", response_model=SaleOut, summary="Sotuvni bekor qilish",
             description="Mahsulot sotuvchi zaxirasiga qaytadi; sotuv statistikadan chiqadi.")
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
        stock.move(db, acc.user, "seller", fid, mid, q, "sale_cancel", s.id, now().date())
    s.status, s.cancelled_at, s.cancelled_by = "cancelled", now(), acc.user.id
    c = db.get(Client, s.client_id)
    audit.log(db, acc.user, "update", "sale", s.id, f"Sotuvni bekor qildi: {c.full_name if c else ''} — "
              f"{audit.som(s.total_uzs)} so'm", before=before, after=audit.snap(s))
    db.commit()
    return _sale_out(db, s)
