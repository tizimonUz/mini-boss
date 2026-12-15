"""Ishlab chiqarish zanjiri hisoblari.

Har bir bajarilgan yozuv (StageWork) topshirilganda keyingi bo'lim tanlanadi (next_stage). Bitta ish bo'linib
turli bo'limlarga ketishi va istalgan tartibda yurishi mumkin.

  berildi(s)    = s ga topshirilgan yozuvlar yig'indisi
  hodimlarda(s) = Σ hodimlar bo'yicha max(0, berilgan − bajargan)   (StageTake kind='give')
                  shundan jarayonda = boshlagan − bajargan (kind='start'), qolgani — "berildi" (hali boshlamagan)
  kutayotgan(s) = berildi(s) − bajarilgan(s) − brak(s) − jarayonda(s)

Eski yozuvlarda next_stage bo'sh: ular modeldagi tartib bo'yicha keyingi yoqilgan bo'limga ketgan deb olinadi.
Upakovka bajarilgani omborga tushadi (keyingi bo'lim yo'q).
"""
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import conflict, not_found
from app.models import (
    STAGE_NAMES,
    STAGES,
    Batch,
    Model,
    StageDefect,
    StageTake,
    StageWork,
)

LAST = "upakovka"


@dataclass
class Chain:
    enabled: list[str]
    done: dict[str, int] = field(default_factory=dict)
    brak: dict[str, int] = field(default_factory=dict)
    # routed[src][dst] — src da bajarilib aniq dst ga topshirilgan son. Qolgani (eski yozuvlar) — default keyingiga.
    routed: dict[str, dict[str, int]] = field(default_factory=dict)
    # taken[stage][worker] — jarayonga olgan; done_by[stage][worker] — bajargan (jarayondagini hisoblash uchun)
    taken: dict[str, dict[int, int]] = field(default_factory=dict)
    done_by: dict[str, dict[int, int]] = field(default_factory=dict)
    # started[stage][worker] — jarayonga o'tkazgan (kind='start')
    started: dict[str, dict[int, int]] = field(default_factory=dict)

    def default_next(self, stage: str) -> str | None:
        if stage == LAST:
            return None
        if stage in self.enabled:
            i = self.enabled.index(stage)
            return self.enabled[i + 1] if i + 1 < len(self.enabled) else None
        later = [s for s in self.enabled if STAGES.index(s) > STAGES.index(stage)]
        return later[0] if later else None

    def prev(self, stage: str) -> str | None:
        """Modeldagi tartib bo'yicha oldingi bo'lim (faqat xabarlar uchun)."""
        if stage not in self.enabled:
            return None
        i = self.enabled.index(stage)
        return self.enabled[i - 1] if i > 0 else None

    def inflow(self, stage: str) -> int:
        total = 0
        for src, done in self.done.items():
            if src == LAST:
                continue
            r = self.routed.get(src, {})
            total += r.get(stage, 0)
            if self.default_next(src) == stage:
                total += done - sum(r.values())
        return total

    def in_process_by(self, stage: str) -> dict[int, int]:
        did = self.done_by.get(stage, {})
        out = {w: q - did.get(w, 0) for w, q in self.taken.get(stage, {}).items()}
        return {w: q for w, q in out.items() if q > 0}

    def in_process(self, stage: str) -> int:
        return sum(self.in_process_by(stage).values())

    def working_by(self, stage: str) -> dict[int, int]:
        """Hodimdagi ishdan jarayonga o'tkazilgani (boshlagan − bajargan)."""
        did = self.done_by.get(stage, {})
        st = self.started.get(stage, {})
        out = {w: min(max(st.get(w, 0) - did.get(w, 0), 0), h) for w, h in self.in_process_by(stage).items()}
        return {w: q for w, q in out.items() if q > 0}

    def given_by(self, stage: str) -> dict[int, int]:
        """Hodimga berilgan, hali jarayonga o'tkazilmagan."""
        work = self.working_by(stage)
        out = {w: h - work.get(w, 0) for w, h in self.in_process_by(stage).items()}
        return {w: q for w, q in out.items() if q > 0}

    def waiting(self, stage: str) -> int:
        if stage == "bichuv":
            return 0
        return (self.inflow(stage) - self.done.get(stage, 0) - self.brak.get(stage, 0)
                - self.in_process(stage))

    def stages(self) -> list[str]:
        """Ko'rsatiladigan bo'limlar: modelda yoqilganlar + ish kelgan boshqa bo'limlar (STAGES tartibida)."""
        used = set(self.enabled) | {s for s, v in self.done.items() if v} | {s for s, v in self.brak.items() if v}
        used |= {s for s, v in self.taken.items() if v}
        for r in self.routed.values():
            used |= {d for d, v in r.items() if v}
        return [s for s in STAGES if s in used]

    def waits(self) -> dict[str, int]:
        return {s: self.waiting(s) for s in self.stages() if s != "bichuv"}

    def add(self, stage: str, qty: int, next_stage: str | None, worker_id: int | None = None) -> None:
        self.done[stage] = self.done.get(stage, 0) + qty
        if worker_id is not None:
            d = self.done_by.setdefault(stage, {})
            d[worker_id] = d.get(worker_id, 0) + qty
        if next_stage is not None:
            r = self.routed.setdefault(stage, {})
            r[next_stage] = r.get(next_stage, 0) + qty

    @property
    def cut(self) -> int:
        return self.done.get("bichuv", 0)

    def check(self) -> None:
        """Hech bir bo'limda kutayotgan son manfiy bo'lmasligi kerak."""
        for s, w in self.waits().items():
            if w < 0:
                came = self.inflow(s)
                raise conflict(
                    "STAGE_QTY_EXCEEDED",
                    f"{STAGE_NAMES[s]} bo'limida son kelgandan oshib ketadi: {STAGE_NAMES[s]}ga {came} ta kelgan, "
                    f"{self.done.get(s, 0)} ta bajarilgan va {self.brak.get(s, 0)} ta brak",
                    {"stage": s, "available": came - self.brak.get(s, 0), "requested": self.done.get(s, 0)})


def worker_maps(db: Session, batch_ids: list[int]):
    """(taken, done_by): partiya → bo'lim → hodim → dona. Faqat jarayonga olingan bo'limlar uchun."""
    taken: dict[int, dict[str, dict[int, int]]] = {}
    done_by: dict[int, dict[str, dict[int, int]]] = {}
    if not batch_ids:
        return taken, done_by
    for bid, st, w, q in db.execute(
        select(StageTake.batch_id, StageTake.stage, StageTake.worker_id, func.sum(StageTake.qty))
        .where(StageTake.batch_id.in_(batch_ids), StageTake.deleted_at.is_(None), StageTake.kind == "give")
        .group_by(StageTake.batch_id, StageTake.stage, StageTake.worker_id)
    ):
        taken.setdefault(bid, {}).setdefault(st, {})[w] = int(q)
    for bid, st, w, q in db.execute(
        select(StageWork.batch_id, StageWork.stage, StageWork.worker_id, func.sum(StageWork.qty))
        .where(StageWork.batch_id.in_(batch_ids), StageWork.deleted_at.is_(None))
        .group_by(StageWork.batch_id, StageWork.stage, StageWork.worker_id)
    ):
        done_by.setdefault(bid, {}).setdefault(st, {})[w] = int(q)
    return taken, done_by


def started_map(db: Session, batch_ids: list[int]) -> dict[int, dict[str, dict[int, int]]]:
    """partiya → bo'lim → hodim → jarayonga o'tkazgan dona (kind='start')."""
    out: dict[int, dict[str, dict[int, int]]] = {}
    if not batch_ids:
        return out
    for bid, st, w, q in db.execute(
        select(StageTake.batch_id, StageTake.stage, StageTake.worker_id, func.sum(StageTake.qty))
        .where(StageTake.batch_id.in_(batch_ids), StageTake.deleted_at.is_(None), StageTake.kind == "start")
        .group_by(StageTake.batch_id, StageTake.stage, StageTake.worker_id)
    ):
        out.setdefault(bid, {}).setdefault(st, {})[w] = int(q)
    return out


def ensure_takes(db: Session, user, chain: "Chain", batch: Batch, stage: str, worker_id: int, qty: int, day) -> None:
    """Hodim qty dona bajardi — bajarilgan har doim berilgan va boshlangan ichida bo'lsin: yetmasa avtomatik
    'give'/'start' yozuvi qo'shiladi (masalan, to'g'ridan-to'g'ri «Bajarildi» kiritilganda). chain.add dan OLDIN."""
    if stage == "bichuv":
        return
    d = chain.done_by.get(stage, {}).get(worker_id, 0)
    t = chain.taken.get(stage, {}).get(worker_id, 0)
    s = chain.started.get(stage, {}).get(worker_id, 0)
    for kind, have, store in (("give", t, chain.taken), ("start", s, chain.started)):
        need = d + qty - have
        if need > 0:
            db.add(StageTake(batch_id=batch.id, stage=stage, worker_id=worker_id, qty=need, date=day, kind=kind,
                             created_by=user.id))
            m = store.setdefault(stage, {})
            m[worker_id] = m.get(worker_id, 0) + need


def release_takes(db: Session, user, chain: "Chain", batch: Batch, stage: str, worker_id: int, qty: int,
                  day) -> None:
    """Bajarilgan yozuv o'chirildi/kamaydi — ish hodimda qolmasin, bo'limga (kutmoqda) qaytsin: hodimning berilgan
    va boshlangan sonidan qty ayriladi (manfiy yozuv bilan)."""
    if stage == "bichuv" or qty <= 0:
        return
    for kind, store in (("give", chain.taken), ("start", chain.started)):
        m = store.setdefault(stage, {})
        q = min(qty, m.get(worker_id, 0))
        if q > 0:
            db.add(StageTake(batch_id=batch.id, stage=stage, worker_id=worker_id, qty=-q, date=day, kind=kind,
                             created_by=user.id))
            m[worker_id] -= q


def routed_map(db: Session, batch_ids: list[int]) -> dict[int, dict[str, dict[str, int]]]:
    """Partiyalar bo'yicha: qaysi bo'limdan qaysi bo'limga qancha topshirilgan (next_stage bo'lgan yozuvlar)."""
    out: dict[int, dict[str, dict[str, int]]] = {}
    if not batch_ids:
        return out
    for bid, src, dst, q in db.execute(
        select(StageWork.batch_id, StageWork.stage, StageWork.next_stage, func.sum(StageWork.qty))
        .where(StageWork.batch_id.in_(batch_ids), StageWork.deleted_at.is_(None), StageWork.next_stage.is_not(None))
        .group_by(StageWork.batch_id, StageWork.stage, StageWork.next_stage)
    ):
        out.setdefault(bid, {}).setdefault(src, {})[dst] = int(q)
    return out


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
    chain.routed = routed_map(db, [batch.id]).get(batch.id, {})
    t, d = worker_maps(db, [batch.id])
    chain.taken, chain.done_by = t.get(batch.id, {}), d.get(batch.id, {})
    chain.started = started_map(db, [batch.id]).get(batch.id, {})
    return chain


def lock_batch(db: Session, batch_id: int) -> Batch:
    b = db.scalar(select(Batch).where(Batch.id == batch_id, Batch.deleted_at.is_(None)).with_for_update()
                  .execution_options(populate_existing=True))
    if b is None:
        raise not_found("Partiya")
    return b


def refresh_batch(batch: Batch, chain: Chain) -> None:
    """cut_qty va holat: bichuv bo'lgan va barcha bo'limlarda kutayotgan ham, jarayonda ham 0 bo'lsa — done."""
    batch.cut_qty = chain.cut or None
    finished = chain.cut > 0 and all(w == 0 and chain.in_process(s) == 0 for s, w in chain.waits().items())
    batch.status = "done" if finished else "open"
