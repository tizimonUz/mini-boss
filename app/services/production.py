"""Ishlab chiqarish zanjiri hisoblari.

kutayotgan(s) = bajarilgan(s_oldingi) − bajarilgan(s) − brak(s)
s_oldingi — modelda yoqilgan oldingi bosqich; ikkinchi bosqich uchun bu bichuv natijasi.
"""
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import conflict, not_found
from app.models import STAGE_NAMES, STAGES, Batch, Model, StageDefect, StageWork


@dataclass
class Chain:
    enabled: list[str]
    done: dict[str, int] = field(default_factory=dict)
    brak: dict[str, int] = field(default_factory=dict)

    def prev(self, stage: str) -> str | None:
        i = self.enabled.index(stage)
        return self.enabled[i - 1] if i > 0 else None

    def waiting(self, stage: str) -> int:
        p = self.prev(stage)
        if p is None:
            return 0
        return self.done.get(p, 0) - self.done.get(stage, 0) - self.brak.get(stage, 0)

    def waits(self) -> dict[str, int]:
        return {s: self.waiting(s) for s in self.enabled[1:]}

    @property
    def cut(self) -> int:
        return self.done.get("bichuv", 0)

    def check(self) -> None:
        """Hech bir bosqichda kutayotgan son manfiy bo'lmasligi kerak."""
        for s in self.enabled[1:]:
            w = self.waiting(s)
            if w < 0:
                p = self.prev(s)
                raise conflict(
                    "STAGE_QTY_EXCEEDED",
                    f"{STAGE_NAMES[s]} bosqichida son oldingi bosqichdan ({STAGE_NAMES[p]}) oshib ketadi: "
                    f"{STAGE_NAMES[p]}da {self.done.get(p, 0)} ta, {STAGE_NAMES[s]}da "
                    f"{self.done.get(s, 0)} ta bajarilgan va {self.brak.get(s, 0)} ta brak",
                    {"stage": s, "available": self.done.get(p, 0) - self.brak.get(s, 0),
                     "requested": self.done.get(s, 0)})


def enabled_stages(model: Model | None) -> list[str]:
    if model is None:
        return ["bichuv"]
    on = {s.stage for s in model.stages if s.enabled} | {"bichuv", "upakovka"}
    return [s for s in STAGES if s in on]


def load_chain(db: Session, batch: Batch, model: Model | None) -> Chain:
    chain = Chain(enabled=enabled_stages(model))
    for stage, qty in db.execute(
        select(StageWork.stage, func.coalesce(func.sum(StageWork.qty), 0))
        .where(StageWork.batch_id == batch.id, StageWork.deleted_at.is_(None)).group_by(StageWork.stage)
    ):
        chain.done[stage] = int(qty)
    for stage, qty in db.execute(
        select(StageDefect.stage, func.coalesce(func.sum(StageDefect.qty), 0))
        .where(StageDefect.batch_id == batch.id, StageDefect.deleted_at.is_(None)).group_by(StageDefect.stage)
    ):
        chain.brak[stage] = int(qty)
    return chain


def lock_batch(db: Session, batch_id: int) -> Batch:
    b = db.scalar(select(Batch).where(Batch.id == batch_id, Batch.deleted_at.is_(None)).with_for_update()
                  .execution_options(populate_existing=True))
    if b is None:
        raise not_found("Partiya")
    return b


def refresh_batch(batch: Batch, chain: Chain) -> None:
    """cut_qty va holat: bichuv bo'lgan va barcha bosqichlarda kutayotgan 0 bo'lsa — done."""
    batch.cut_qty = chain.cut or None
    finished = chain.cut > 0 and all(w == 0 for w in chain.waits().values())
    batch.status = "done" if finished else "open"
