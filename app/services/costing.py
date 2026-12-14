"""Tannarx (faqat boshliq ko'radi).

1 dona ishlab chiqarish tannarxi (partiya bo'yicha):
    mato ulushi   = partiyaga berilgan mato puli / bichilgan dona
    ish haqi      = har bir bo'lim uchun 1 donaga to'langan o'rtacha haq (Σ summa / Σ dona) yig'indisi
    ishlab chiqarish = mato ulushi + ish haqi                     (masalan 200 000)
    tannarx       = ishlab chiqarish + boshliq qo'shgan xarajat   (masalan + 50 000 = 250 000)

Tayyor mahsulot partiyalar bo'yicha saqlanadi: partiyada qolgan = upakovka − faol sotuvlarda olingan.
Sotuv FIFO: eng eski partiyadan boshlab olinadi.
"""
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    STAGES,
    Batch,
    BatchMaterial,
    RawMaterial,
    Sale,
    SaleItem,
    SaleItemLot,
    StageWork,
)


@dataclass
class BatchCost:
    batch_id: int
    material_uzs: int = 0
    cut_qty: int = 0
    material_unit: int = 0
    stages: list[dict] = field(default_factory=list)  # [{stage, qty, amount_uzs, unit_uzs}]
    wages_unit: int = 0
    production_unit: int = 0
    overhead_unit: int = 0
    unit_cost: int = 0
    produced_qty: int = 0
    sold_qty: int = 0

    @property
    def available_qty(self) -> int:
        return self.produced_qty - self.sold_qty


def _r(x: Decimal) -> int:
    return int(x.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def sold_by_batch(db: Session, batch_ids: list[int], exclude_sale_id: int | None = None) -> dict[int, int]:
    """Faol (bekor qilinmagan) sotuvlarda har bir partiyadan olingan dona."""
    if not batch_ids:
        return {}
    stmt = (select(SaleItemLot.batch_id, func.sum(SaleItemLot.qty))
            .join(SaleItem, SaleItem.id == SaleItemLot.sale_item_id).join(Sale, Sale.id == SaleItem.sale_id)
            .where(SaleItemLot.batch_id.in_(batch_ids), Sale.status == "active", Sale.deleted_at.is_(None))
            .group_by(SaleItemLot.batch_id))
    if exclude_sale_id is not None:
        stmt = stmt.where(Sale.id != exclude_sale_id)
    return {b: int(q) for b, q in db.execute(stmt)}


def batch_costs(db: Session, batches: list[Batch], with_stock: bool = True) -> dict[int, BatchCost]:
    return batch_costs_by_id(db, {b.id: (b.overhead_uzs or 0, b.cut_qty or 0) for b in batches}, with_stock)


def batch_costs_by_id(db: Session, info: dict[int, tuple[int, int]], with_stock: bool = True) -> dict[int, BatchCost]:
    """info: batch_id -> (overhead_uzs, cut_qty). with_stock=False — sotilgan/qolgan dona hisoblanmaydi (tezroq)."""
    ids = list(info)
    out = {bid: BatchCost(batch_id=bid, overhead_unit=o, cut_qty=c) for bid, (o, c) in info.items()}
    if not ids:
        return out
    # mato puli: kg × (lot jami so'm / lot kg)
    for bid, kg, total, weight in db.execute(
        select(BatchMaterial.batch_id, BatchMaterial.kg, RawMaterial.total_uzs, RawMaterial.weight_kg)
        .join(RawMaterial, RawMaterial.id == BatchMaterial.raw_material_id).where(BatchMaterial.batch_id.in_(ids))
    ):
        out[bid].material_uzs += _r(Decimal(total) * kg / weight) if weight else 0
    per_stage: dict[int, dict[str, tuple[int, int]]] = {}
    for bid, stage, qty, amount in db.execute(
        select(StageWork.batch_id, StageWork.stage, func.sum(StageWork.qty), func.sum(StageWork.amount_uzs))
        .where(StageWork.batch_id.in_(ids), StageWork.deleted_at.is_(None))
        .group_by(StageWork.batch_id, StageWork.stage)
    ):
        per_stage.setdefault(bid, {})[stage] = (int(qty), int(amount))
    sold = sold_by_batch(db, ids) if with_stock else {}
    for bid, c in out.items():
        stages = per_stage.get(bid, {})
        c.produced_qty = stages.get("upakovka", (0, 0))[0]
        c.sold_qty = sold.get(bid, 0)
        cut = stages.get("bichuv", (0, 0))[0] or c.cut_qty
        c.cut_qty = cut
        material_unit = Decimal(c.material_uzs) / cut if cut else Decimal(0)
        wages_unit = Decimal(0)
        for s in STAGES:
            if s in stages and stages[s][0]:
                q, a = stages[s]
                unit = Decimal(a) / q
                wages_unit += unit
                c.stages.append({"stage": s, "qty": q, "amount_uzs": a, "unit_uzs": _r(unit)})
        c.material_unit = _r(material_unit)
        c.wages_unit = _r(wages_unit)
        c.production_unit = _r(material_unit + wages_unit)
        c.unit_cost = c.production_unit + c.overhead_unit
    return out


def lot_costs(db: Session, sale_item_ids: list[int] | None = None, items_subq=None) -> dict[int, int]:
    """Sotuv qatori → tannarx (Σ partiyadan olingan dona × partiya tannarxi).
    sale_item_ids yoki items_subq (id ustunli subquery) beriladi."""
    q = select(SaleItemLot.sale_item_id, SaleItemLot.batch_id, SaleItemLot.qty)
    if items_subq is not None:
        q = q.where(SaleItemLot.sale_item_id.in_(select(items_subq.c.id)))
        out: dict[int, int] = {}
    else:
        if not sale_item_ids:
            return {}
        q = q.where(SaleItemLot.sale_item_id.in_(sale_item_ids))
        out = {i: 0 for i in sale_item_ids}
    lots = db.execute(q).all()
    bids = {b for _, b, _ in lots}
    info = {bid: (o or 0, c or 0) for bid, o, c in db.execute(
        select(Batch.id, Batch.overhead_uzs, Batch.cut_qty).where(Batch.id.in_(bids)))} if bids else {}
    costs = batch_costs_by_id(db, info, with_stock=False)
    for item_id, bid, qty in lots:
        out[item_id] = out.get(item_id, 0) + qty * costs[bid].unit_cost
    return out
