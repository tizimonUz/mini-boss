"""Statistika (faqat boshliq) va faoliyat lentasi.

Har bir raqam batafsil ro'yxatlar yig'indisiga teng: masalan overview dagi tushum = /sales (status=active)
ro'yxatidagi total_uzs yig'indisi, xarajat = /expenses dagi amount_uzs yig'indisi va hokazo.
Sotuvning har bir qatori qaysi filial mahsuloti ekanini biladi (sale_items.filial_id), shuning uchun tushum va
sodda foyda filial kesimida ham hisoblanadi.
"""
from datetime import date, datetime, time
from decimal import Decimal

from fastapi import APIRouter, Depends
from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import Page, Period, access, current_user
from app.errors import forbidden
from app.models import (
    STAGE_NAMES,
    STAGES,
    ActivityLog,
    Advance,
    Batch,
    Client,
    Expense,
    Filial,
    Model,
    RawMaterial,
    Sale,
    SaleItem,
    StageDefect,
    StageWork,
    StockBalance,
    User,
    Worker,
)
from app.perms import Access
from app.schemas import Out, PageOut, TkDateTime
from app.services.costing import batch_costs, lot_costs
from app.services.production import Chain, enabled_stages, routed_map, worker_maps

router = APIRouter(prefix="/stats", tags=["Statistika"])
activity_router = APIRouter(tags=["Faoliyat lentasi"])


def _range(stmt: Select, col, per: Period) -> Select:
    if per.from_:
        stmt = stmt.where(col >= per.from_)
    if per.to:
        stmt = stmt.where(col <= per.to)
    return stmt


def _works(per: Period, filial_id: int | None) -> Select:
    stmt = (select(StageWork).join(Batch, Batch.id == StageWork.batch_id)
            .where(StageWork.deleted_at.is_(None), Batch.deleted_at.is_(None)))
    if filial_id is not None:
        stmt = stmt.where(Batch.filial_id == filial_id)
    return _range(stmt, StageWork.date, per)


def _i(v) -> int:
    return int(v or 0)


def _filials(db: Session, filial_id: int | None) -> list[Filial]:
    stmt = select(Filial).order_by(Filial.id)
    if filial_id is not None:
        stmt = stmt.where(Filial.id == filial_id)
    return list(db.scalars(stmt))


def _sold(per: Period, filial_id: int | None = None) -> Select:
    """Faol sotuvlar qatorlari (davr bo'yicha), ixtiyoriy filial filtri bilan."""
    stmt = (select(SaleItem.id, SaleItem.sale_id, SaleItem.model_id, SaleItem.filial_id, SaleItem.qty,
                   SaleItem.amount_uzs, Sale.client_id, Sale.date)
            .join(Sale, Sale.id == SaleItem.sale_id).where(Sale.deleted_at.is_(None), Sale.status == "active"))
    if filial_id is not None:
        stmt = stmt.where(SaleItem.filial_id == filial_id)
    return _range(stmt, Sale.date, per)


def _sales_totals(db: Session, per: Period, filial_id: int | None = None) -> tuple[int, int, int]:
    s = _sold(per, filial_id).subquery()
    row = db.execute(select(func.sum(s.c.amount_uzs), func.sum(s.c.qty), func.count(func.distinct(s.c.sale_id)))).one()
    return _i(row[0]), _i(row[1]), _i(row[2])


def _sold_costs(db: Session, per: Period, filial_id: int | None = None) -> list[tuple[tuple, int]]:
    """Faol sotuv qatorlari va har birining tannarxi: [((item_id, filial_id, model_id, qty, amount, date, sale_id),
    tannarx)]."""
    s = _sold(per, filial_id).subquery()
    rows = db.execute(select(s.c.id, s.c.filial_id, s.c.model_id, s.c.qty, s.c.amount_uzs, s.c.date,
                             s.c.sale_id)).all()
    costs = lot_costs(db, items_subq=s)
    return [(tuple(r), costs.get(r[0], 0)) for r in rows]


@router.get("/overview", summary="Umumiy ko'rsatkichlar (filial kesimida)",
            description="Ishlab chiqarilgan dona (upakovka); sotilgan dona va tushum; sotilgan mahsulot tannarxi va "
                        "sof foyda (tushum − tannarx); xomashyo xaridi; xarajatlar; hisoblangan ish haqi; sodda foyda "
                        "(kassa usuli) = tushum − xomashyo − xarajat − ish haqi.")
def overview(per: Period = Depends(), filial_id: int | None = None, _: Access = Depends(access("stats")),
             db: Session = Depends(get_db)):
    rows = []
    cogs_by_filial: dict[int, int] = {}
    for r, c in _sold_costs(db, per, filial_id):
        cogs_by_filial[r[1]] = cogs_by_filial.get(r[1], 0) + c
    for f in _filials(db, filial_id):
        w = _works(per, f.id).subquery()
        produced = _i(db.scalar(select(func.sum(w.c.qty)).where(w.c.stage == "upakovka")))
        wages = _i(db.scalar(select(func.sum(w.c.amount_uzs))))
        raw = _i(db.scalar(_range(select(func.sum(RawMaterial.total_uzs)).where(
            RawMaterial.deleted_at.is_(None), RawMaterial.filial_id == f.id), RawMaterial.date, per)))
        exp = _i(db.scalar(_range(select(func.sum(Expense.amount_uzs)).where(
            Expense.deleted_at.is_(None), Expense.filial_id == f.id), Expense.date, per)))
        revenue, sold, _n = _sales_totals(db, per, f.id)
        cogs = cogs_by_filial.get(f.id, 0)
        rows.append({"filial_id": f.id, "filial_name": f.name, "produced_qty": produced, "sold_qty": sold,
                     "revenue_uzs": revenue, "cost_of_goods_uzs": cogs, "net_profit_uzs": revenue - cogs,
                     "raw_purchase_uzs": raw, "expenses_uzs": exp, "wages_uzs": wages,
                     "simple_profit_uzs": revenue - raw - exp - wages})
    keys = ("produced_qty", "sold_qty", "revenue_uzs", "cost_of_goods_uzs", "net_profit_uzs", "raw_purchase_uzs",
            "expenses_uzs", "wages_uzs", "simple_profit_uzs")
    totals: dict = {k: sum(r[k] for r in rows) for k in keys}
    totals["sales_count"] = _sales_totals(db, per, filial_id)[2]
    return {"from": per.from_, "to": per.to, "filial_id": filial_id, "by_filial": rows, "totals": totals}


@router.get("/production", summary="Ishlab chiqarish",
            description="Bosqichlar bo'yicha bajarilgan dona va brak; model va kun kesimi; ochiq partiyalar va har "
                        "bosqichda kutayotgan dona.")
def production(per: Period = Depends(), filial_id: int | None = None, _: Access = Depends(access("stats")),
               db: Session = Depends(get_db)):
    w = _works(per, filial_id).subquery()
    dstmt = (select(StageDefect).join(Batch, Batch.id == StageDefect.batch_id)
             .where(StageDefect.deleted_at.is_(None), Batch.deleted_at.is_(None)))
    if filial_id is not None:
        dstmt = dstmt.where(Batch.filial_id == filial_id)
    d = _range(dstmt, StageDefect.date, per).subquery()
    done = dict(db.execute(select(w.c.stage, func.sum(w.c.qty)).group_by(w.c.stage)).all())
    brak = dict(db.execute(select(d.c.stage, func.sum(d.c.qty)).group_by(d.c.stage)).all())
    by_stage = [{"stage": s, "name": STAGE_NAMES[s], "done": _i(done.get(s)), "brak": _i(brak.get(s))} for s in STAGES]

    bm = select(Batch.id.label("bid"), Batch.model_id).subquery()
    model_rows = db.execute(
        select(bm.c.model_id, Model.name, w.c.stage, func.sum(w.c.qty))
        .join(bm, bm.c.bid == w.c.batch_id).join(Model, Model.id == bm.c.model_id)
        .group_by(bm.c.model_id, Model.name, w.c.stage)).all()
    model_brak = dict(db.execute(select(bm.c.model_id, func.sum(d.c.qty)).join(bm, bm.c.bid == d.c.batch_id)
                                 .group_by(bm.c.model_id)).all())
    by_model: dict[int, dict] = {}
    for mid, name, stage, qty in model_rows:
        r = by_model.setdefault(mid, {"model_id": mid, "model_name": name, "cut": 0, "produced": 0, "brak": 0})
        if stage == "bichuv":
            r["cut"] += _i(qty)
        if stage == "upakovka":
            r["produced"] += _i(qty)
    for mid, q in model_brak.items():
        if mid in by_model:
            by_model[mid]["brak"] = _i(q)
        elif mid is not None:
            m = db.get(Model, mid)
            by_model[mid] = {"model_id": mid, "model_name": m.name if m else None, "cut": 0, "produced": 0,
                             "brak": _i(q)}

    day_rows = db.execute(select(w.c.date, w.c.stage, func.sum(w.c.qty)).group_by(w.c.date, w.c.stage)).all()
    day_brak = dict(db.execute(select(d.c.date, func.sum(d.c.qty)).group_by(d.c.date)).all())
    by_day: dict[date, dict] = {}
    for dt, stage, qty in day_rows:
        r = by_day.setdefault(dt, {"date": dt, "cut": 0, "produced": 0, "done_all_stages": 0, "brak": 0})
        r["done_all_stages"] += _i(qty)
        if stage == "bichuv":
            r["cut"] += _i(qty)
        if stage == "upakovka":
            r["produced"] += _i(qty)
    for dt, q in day_brak.items():
        by_day.setdefault(dt, {"date": dt, "cut": 0, "produced": 0, "done_all_stages": 0, "brak": 0})["brak"] = _i(q)

    ob = select(Batch).where(Batch.deleted_at.is_(None), Batch.status == "open")
    if filial_id is not None:
        ob = ob.where(Batch.filial_id == filial_id)
    open_batches, waiting_total = [], {s: 0 for s in STAGES[1:]}
    batches = list(db.scalars(ob.order_by(Batch.id)))
    ids = [b.id for b in batches]
    done_map: dict[int, dict[str, int]] = {}
    brak_map: dict[int, dict[str, int]] = {}
    if ids:
        for bid, stage, q in db.execute(select(StageWork.batch_id, StageWork.stage, func.sum(StageWork.qty))
                                        .where(StageWork.batch_id.in_(ids), StageWork.deleted_at.is_(None))
                                        .group_by(StageWork.batch_id, StageWork.stage)):
            done_map.setdefault(bid, {})[stage] = _i(q)
        for bid, stage, q in db.execute(select(StageDefect.batch_id, StageDefect.stage, func.sum(StageDefect.qty))
                                        .where(StageDefect.batch_id.in_(ids), StageDefect.deleted_at.is_(None))
                                        .group_by(StageDefect.batch_id, StageDefect.stage)):
            brak_map.setdefault(bid, {})[stage] = _i(q)
    mids = {b.model_id for b in batches if b.model_id}
    models = {m.id: m for m in db.scalars(select(Model).where(Model.id.in_(mids)))} if mids else {}
    routes = routed_map(db, [b.id for b in batches])
    taken, done_by = worker_maps(db, [b.id for b in batches])
    for b in batches:
        m = models.get(b.model_id) if b.model_id else None
        chain = Chain(enabled=enabled_stages(m), done=done_map.get(b.id, {}), brak=brak_map.get(b.id, {}),
                      routed=routes.get(b.id, {}), taken=taken.get(b.id, {}), done_by=done_by.get(b.id, {}))
        waits = chain.waits()
        for s, n in waits.items():
            waiting_total[s] = waiting_total.get(s, 0) + n
        open_batches.append({"batch_id": b.id, "code": b.code, "filial_id": b.filial_id, "model_id": b.model_id,
                             "model_name": m.name if m else None, "cut_qty": b.cut_qty or 0, "waiting": waits})
    return {"from": per.from_, "to": per.to, "filial_id": filial_id, "by_stage": by_stage,
            "by_model": sorted(by_model.values(), key=lambda r: -r["produced"]),
            "by_day": [by_day[k] for k in sorted(by_day)], "open_batches": open_batches,
            "waiting_by_stage": waiting_total,
            "totals": {"cut": _i(done.get("bichuv")), "produced": _i(done.get("upakovka")),
                       "brak": sum(_i(v) for v in brak.values()), "open_batches": len(open_batches)}}


@router.get("/workers", summary="Hodimlar",
            description="Faol hodimlar soni; har bir hodim bo'yicha dona, ish haqi, avans; reyting (ish haqi bo'yicha "
                        "kamayish tartibida); davr ichida ishi bo'lmagan faol hodimlar. Guruhlash: filial, lavozim.")
def workers_stats(per: Period = Depends(), filial_id: int | None = None, _: Access = Depends(access("stats")),
                  db: Session = Depends(get_db)):
    w = _works(per, filial_id).subquery()
    work = {r[0]: (_i(r[1]), _i(r[2])) for r in db.execute(
        select(w.c.worker_id, func.sum(w.c.qty), func.sum(w.c.amount_uzs)).group_by(w.c.worker_id))}
    adv = dict(db.execute(_range(select(Advance.worker_id, func.sum(Advance.amount_uzs))
                                 .where(Advance.deleted_at.is_(None)), Advance.date, per)
                          .group_by(Advance.worker_id)).all())
    ws = select(Worker)
    if filial_id is not None:
        ws = ws.where(Worker.filial_id == filial_id)
    rows, idle = [], []
    for wk in db.scalars(ws.order_by(Worker.id)):
        qty, earned = work.get(wk.id, (0, 0))
        a = _i(adv.get(wk.id))
        if wk.is_active and qty == 0:
            idle.append({"worker_id": wk.id, "full_name": wk.full_name, "filial_id": wk.filial_id,
                         "position": wk.position})
        if qty or earned or a or wk.is_active:
            rows.append({"worker_id": wk.id, "full_name": wk.full_name, "filial_id": wk.filial_id,
                         "position": wk.position, "is_active": wk.is_active, "qty": qty, "earned_uzs": earned,
                         "advances_uzs": a})
    rows.sort(key=lambda r: (-r["earned_uzs"], r["full_name"]))
    for i, r in enumerate(rows, 1):
        r["rank"] = i

    def group(key: str) -> list[dict]:
        g: dict = {}
        for r in rows:
            x = g.setdefault(r[key], {key: r[key], "workers": 0, "qty": 0, "earned_uzs": 0, "advances_uzs": 0})
            x["workers"] += 1
            x["qty"] += r["qty"]
            x["earned_uzs"] += r["earned_uzs"]
            x["advances_uzs"] += r["advances_uzs"]
        return [g[k] for k in sorted(g)]

    active = sum(1 for r in rows if r["is_active"])
    return {"from": per.from_, "to": per.to, "filial_id": filial_id, "active_workers": active, "ranking": rows,
            "idle_active_workers": idle, "by_filial": group("filial_id"), "by_position": group("position"),
            "totals": {"qty": sum(r["qty"] for r in rows), "earned_uzs": sum(r["earned_uzs"] for r in rows),
                       "advances_uzs": sum(r["advances_uzs"] for r in rows)}}


@router.get("/stock", summary="Qoldiqlar (hozirgi holat)",
            description="Xomashyo qoldig'i (kg va so'm; so'm = jami × qoldiq/kg); tayyor mahsulot qoldig'i; "
                        "filial omboridagi tayyor mahsulot (dona va tannarx bo'yicha qiymati). Guruhlash: filial, model.")
def stock_stats(filial_id: int | None = None, _: Access = Depends(access("stats")), db: Session = Depends(get_db)):
    raw_rows = []
    for f in _filials(db, filial_id):
        lots = db.scalars(select(RawMaterial).where(RawMaterial.deleted_at.is_(None), RawMaterial.filial_id == f.id,
                                                    RawMaterial.remaining_kg > 0)).all()
        kg = sum((r.remaining_kg for r in lots), Decimal("0"))
        uzs = sum(int((Decimal(r.total_uzs) * r.remaining_kg / r.weight_kg).quantize(Decimal("1"))) for r in lots)
        raw_rows.append({"filial_id": f.id, "filial_name": f.name, "lots": len(lots), "remaining_kg": str(kg),
                         "remaining_uzs": uzs})
    fs = (select(StockBalance.filial_id, StockBalance.model_id, Model.name, StockBalance.qty)
          .join(Model, Model.id == StockBalance.model_id).where(StockBalance.location == "filial", StockBalance.qty > 0))
    if filial_id is not None:
        fs = fs.where(StockBalance.filial_id == filial_id)
    finished = [{"filial_id": a, "model_id": b, "model_name": c, "qty": d}
                for a, b, c, d in db.execute(fs.order_by(StockBalance.filial_id, Model.name))]
    # ombordagi tayyor mahsulot qiymati tannarx bo'yicha (partiyalardagi qolgan × partiya tannarxi)
    bq = select(Batch).where(Batch.deleted_at.is_(None), Batch.model_id.is_not(None))
    if filial_id is not None:
        bq = bq.where(Batch.filial_id == filial_id)
    value: dict[tuple[int, int], int] = {}
    batches = list(db.scalars(bq))
    costs = batch_costs(db, batches)
    for b in batches:
        c = costs[b.id]
        if c.available_qty > 0:
            key = (b.filial_id, b.model_id)
            value[key] = value.get(key, 0) + c.available_qty * c.unit_cost
    for r in finished:
        r["value_uzs"] = value.get((r["filial_id"], r["model_id"]), 0)
        r["avg_cost_uzs"] = round(r["value_uzs"] / r["qty"]) if r["qty"] else 0
    return {"filial_id": filial_id, "raw_materials": raw_rows, "finished": finished,
            "totals": {"raw_kg": str(sum((Decimal(r["remaining_kg"]) for r in raw_rows), Decimal("0"))),
                       "raw_uzs": sum(r["remaining_uzs"] for r in raw_rows),
                       "finished_qty": sum(r["qty"] for r in finished),
                       "finished_value_uzs": sum(r["value_uzs"] for r in finished)}}


@router.get("/profit", summary="Sof foyda (sotuv − tannarx)",
            description="Faqat boshliq. Har bir sotilgan mahsulot: sotuv narxi, tannarxi (mato + bo'limlar + qo'shimcha "
                        "xarajat) va sof foyda. Umumiy jami va model, filial, kun kesimida.")
def profit(per: Period = Depends(), filial_id: int | None = None, _: Access = Depends(access("stats")),
           db: Session = Depends(get_db)):
    rows = _sold_costs(db, per, filial_id)
    names = dict(db.execute(select(Model.id, Model.name)).all())
    fnames = dict(db.execute(select(Filial.id, Filial.name)).all())

    def group(key_fn, label_fn) -> list[dict]:
        g: dict = {}
        for (_iid, fid, mid, qty, amount, d, _sid), cost in rows:
            k = key_fn(fid, mid, d)
            x = g.setdefault(k, {**label_fn(k), "qty": 0, "revenue_uzs": 0, "cost_uzs": 0, "profit_uzs": 0})
            x["qty"] += qty
            x["revenue_uzs"] += amount
            x["cost_uzs"] += cost
            x["profit_uzs"] += amount - cost
        out = [g[k] for k in sorted(g)]
        for x in out:
            x["avg_price_uzs"] = round(x["revenue_uzs"] / x["qty"]) if x["qty"] else 0
            x["avg_cost_uzs"] = round(x["cost_uzs"] / x["qty"]) if x["qty"] else 0
        return out

    by_model = sorted(group(lambda f, m, d: m, lambda m: {"model_id": m, "model_name": names.get(m)}),
                      key=lambda x: -x["profit_uzs"])
    by_filial = group(lambda f, m, d: f, lambda f: {"filial_id": f, "filial_name": fnames.get(f)})
    by_day = group(lambda f, m, d: d, lambda d: {"date": d})
    revenue = sum(r[0][4] for r in rows)
    cost = sum(c for _, c in rows)
    return {"from": per.from_, "to": per.to, "filial_id": filial_id,
            "totals": {"qty": sum(r[0][3] for r in rows), "revenue_uzs": revenue, "cost_uzs": cost,
                       "profit_uzs": revenue - cost,
                       "margin_percent": round((revenue - cost) * 100 / revenue, 1) if revenue else 0},
            "by_model": by_model, "by_filial": by_filial, "by_day": by_day}


@router.get("/batch-costs", summary="Partiyalar tannarxi",
            description="Faqat boshliq. Har bir partiya: 1 dona mato ulushi, bo'limlar haqi, ishlab chiqarish tannarxi, "
                        "qo'shimcha xarajat (PUT /batches/{id}/overhead) va yakuniy tannarx; ishlab chiqarilgan, "
                        "sotilgan va omborda qolgan dona. in_stock=true — faqat omborda mahsuloti borlar.")
def batch_cost_list(filial_id: int | None = None, model_id: int | None = None, in_stock: bool | None = None,
                    _: Access = Depends(access("stats")), db: Session = Depends(get_db)):
    bq = select(Batch).where(Batch.deleted_at.is_(None), Batch.model_id.is_not(None))
    if filial_id is not None:
        bq = bq.where(Batch.filial_id == filial_id)
    if model_id is not None:
        bq = bq.where(Batch.model_id == model_id)
    batches = list(db.scalars(bq.order_by(Batch.id.desc())))
    costs = batch_costs(db, batches)
    names = dict(db.execute(select(Model.id, Model.name)).all())
    out = []
    for b in batches:
        c = costs[b.id]
        if in_stock and c.available_qty <= 0:
            continue
        out.append({"batch_id": b.id, "code": b.code, "filial_id": b.filial_id, "model_id": b.model_id,
                    "model_name": names.get(b.model_id), "status": b.status, "cut_qty": c.cut_qty,
                    "material_unit_uzs": c.material_unit, "wages_unit_uzs": c.wages_unit,
                    "production_unit_uzs": c.production_unit, "overhead_unit_uzs": c.overhead_unit,
                    "unit_cost_uzs": c.unit_cost, "produced_qty": c.produced_qty, "sold_qty": c.sold_qty,
                    "available_qty": c.available_qty})
    return out


@router.get("/sales", summary="Sotuv", description="Sotilgan dona va summa (faqat faol sotuvlar). "
            "Guruhlash: filial, model, mijoz, kun. filial_id — faqat shu filial mahsuloti.")
def sales_stats(per: Period = Depends(), filial_id: int | None = None, _: Access = Depends(access("stats")),
                db: Session = Depends(get_db)):
    s = _sold(per, filial_id).subquery()
    amount, qty = func.sum(s.c.amount_uzs), func.sum(s.c.qty)
    by_filial = [{"filial_id": a, "filial_name": b, "sales": _i(c), "qty": _i(d), "amount_uzs": _i(e)}
                 for a, b, c, d, e in db.execute(
        select(s.c.filial_id, Filial.name, func.count(func.distinct(s.c.sale_id)), qty, amount)
        .join(Filial, Filial.id == s.c.filial_id).group_by(s.c.filial_id, Filial.name).order_by(s.c.filial_id))]
    by_model = [{"model_id": a, "model_name": b, "qty": _i(c), "amount_uzs": _i(d)} for a, b, c, d in db.execute(
        select(s.c.model_id, Model.name, qty, amount).join(Model, Model.id == s.c.model_id)
        .group_by(s.c.model_id, Model.name).order_by(amount.desc()))]
    by_client = [{"client_id": a, "full_name": b, "sales": _i(c), "qty": _i(d), "amount_uzs": _i(e)}
                 for a, b, c, d, e in db.execute(
        select(s.c.client_id, Client.full_name, func.count(func.distinct(s.c.sale_id)), qty, amount)
        .join(Client, Client.id == s.c.client_id).group_by(s.c.client_id, Client.full_name).order_by(amount.desc()))]
    by_day = [{"date": a, "sales": _i(b), "qty": _i(c), "amount_uzs": _i(d)} for a, b, c, d in db.execute(
        select(s.c.date, func.count(func.distinct(s.c.sale_id)), qty, amount).group_by(s.c.date).order_by(s.c.date))]
    revenue, total_qty, count = _sales_totals(db, per, filial_id)
    return {"from": per.from_, "to": per.to, "filial_id": filial_id, "by_filial": by_filial, "by_model": by_model,
            "by_client": by_client, "by_day": by_day,
            "totals": {"sales": count, "qty": total_qty, "amount_uzs": revenue}}


@router.get("/finance", summary="Moliya (filial va oy kesimida)",
            description="Xomashyo xaridi, xarajatlar (nomi bo'yicha), ish haqi, avans, tushum — filial va oy "
                        "kesimida.")
def finance(per: Period = Depends(), filial_id: int | None = None, _: Access = Depends(access("stats")),
            db: Session = Depends(get_db)):
    def month(col):
        return func.date_format(col, "%Y-%m")

    out: dict[tuple[int, str], dict] = {}

    def cell(fid: int, m: str) -> dict:
        return out.setdefault((fid, m), {"filial_id": fid, "month": m, "raw_purchase_uzs": 0, "expenses_uzs": 0,
                                         "wages_uzs": 0, "advances_uzs": 0, "revenue_uzs": 0})

    def fil(stmt, col):
        return stmt.where(col == filial_id) if filial_id is not None else stmt

    for fid, m, v in db.execute(fil(_range(select(RawMaterial.filial_id, month(RawMaterial.date),
                                                  func.sum(RawMaterial.total_uzs))
                                           .where(RawMaterial.deleted_at.is_(None)), RawMaterial.date, per),
                                    RawMaterial.filial_id).group_by(RawMaterial.filial_id, month(RawMaterial.date))):
        cell(fid, m)["raw_purchase_uzs"] = _i(v)
    for fid, m, v in db.execute(fil(_range(select(Expense.filial_id, month(Expense.date), func.sum(Expense.amount_uzs))
                                           .where(Expense.deleted_at.is_(None)), Expense.date, per), Expense.filial_id)
                                .group_by(Expense.filial_id, month(Expense.date))):
        cell(fid, m)["expenses_uzs"] = _i(v)
    w = _works(per, filial_id).add_columns(Batch.filial_id.label("fid")).subquery()
    for fid, m, v in db.execute(select(w.c.fid, month(w.c.date), func.sum(w.c.amount_uzs))
                                .group_by(w.c.fid, month(w.c.date))):
        cell(fid, m)["wages_uzs"] = _i(v)
    for fid, m, v in db.execute(fil(_range(select(Worker.filial_id, month(Advance.date), func.sum(Advance.amount_uzs))
                                           .join(Worker, Worker.id == Advance.worker_id)
                                           .where(Advance.deleted_at.is_(None)), Advance.date, per), Worker.filial_id)
                                .group_by(Worker.filial_id, month(Advance.date))):
        cell(fid, m)["advances_uzs"] = _i(v)
    expenses_by_name = [{"filial_id": a, "name": b, "amount_uzs": _i(c)} for a, b, c in db.execute(
        fil(_range(select(Expense.filial_id, Expense.name, func.sum(Expense.amount_uzs))
                   .where(Expense.deleted_at.is_(None)), Expense.date, per), Expense.filial_id)
        .group_by(Expense.filial_id, Expense.name).order_by(Expense.filial_id, func.sum(Expense.amount_uzs).desc()))]
    sold = _sold(per, filial_id).subquery()
    for fid, m, v in db.execute(select(sold.c.filial_id, month(sold.c.date), func.sum(sold.c.amount_uzs))
                                .group_by(sold.c.filial_id, month(sold.c.date))):
        cell(fid, m)["revenue_uzs"] = _i(v)
    rows = [out[k] for k in sorted(out)]
    keys = ("raw_purchase_uzs", "expenses_uzs", "wages_uzs", "advances_uzs", "revenue_uzs")
    totals: dict = {k: sum(r[k] for r in rows) for k in keys}
    return {"from": per.from_, "to": per.to, "filial_id": filial_id, "by_filial_month": rows,
            "expenses_by_name": expenses_by_name, "totals": totals}


# ---------- faoliyat lentasi ----------
class ActivityOut(Out):
    id: int
    user_id: int | None
    user_name: str | None = None
    role: str | None
    filial_id: int | None
    action: str
    entity: str
    entity_id: int | None
    text: str
    before: dict | None
    after: dict | None
    at: TkDateTime


@activity_router.get("/activity", response_model=PageOut[ActivityOut], summary="Faoliyat lentasi",
                     description="Boshliq — hammasi; bosh manager — yordamchi managerlar va 1-filial yozuvlari. "
                                 "Filtr: user_id, filial_id, from, to, entity, action. Faqat o'qish.")
def activity(pg: Page = Depends(), per: Period = Depends(), user_id: int | None = None,
             filial_id: int | None = None, entity: str | None = None, action: str | None = None,
             user: User = Depends(current_user), db: Session = Depends(get_db)):
    stmt = select(ActivityLog)
    if user.role == "head_manager":
        stmt = stmt.where(or_(ActivityLog.role == "assistant_manager", ActivityLog.filial_id == user.filial_id))
    elif user.role != "boss":
        raise forbidden()
    if user_id:
        stmt = stmt.where(ActivityLog.user_id == user_id)
    if filial_id:
        stmt = stmt.where(ActivityLog.filial_id == filial_id)
    if entity:
        stmt = stmt.where(ActivityLog.entity == entity)
    if action:
        stmt = stmt.where(ActivityLog.action == action)
    if per.from_:
        stmt = stmt.where(ActivityLog.at >= datetime.combine(per.from_, time.min))
    if per.to:
        stmt = stmt.where(ActivityLog.at <= datetime.combine(per.to, time.max))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(ActivityLog.id.desc()).offset(pg.offset).limit(pg.limit)).all()
    ids = {r.user_id for r in rows if r.user_id}
    names = dict(db.execute(select(User.id, User.full_name).where(User.id.in_(ids))).all()) if ids else {}
    items = []
    for r in rows:
        o = ActivityOut.model_validate(r)
        o.user_name = names.get(r.user_id)
        items.append(o)
    return PageOut(items=items, total=total)


