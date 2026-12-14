"""Modellar: umumiy katalog (barcha filiallar uchun bitta), qismlar va 8 ta bosqich."""
import io
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Query, UploadFile
from PIL import Image, UnidentifiedImageError
from pydantic import Field, field_validator
from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session

from app import audit
from app.config import now, settings
from app.db import get_db
from app.deps import Page, access
from app.errors import AppError, conflict, not_found, validation
from app.models import (
    ALWAYS_ON,
    STAGES,
    Batch,
    IssueItem,
    Model,
    ModelPart,
    ModelStage,
    SaleItem,
    SellerPrice,
    StageWork,
    StockBalance,
)
from app.perms import Access
from app.schemas import In, Name, Out, PageOut, ShortText, Som, StageCode, TkDateTime

router = APIRouter(prefix="/models", tags=["Modellar"])

MAX_PHOTO = 5 * 1024 * 1024
FORMATS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}


class PartIn(In):
    name: Name
    sort: int = Field(0, ge=0, le=1000)


class StageIn(In):
    stage: StageCode
    enabled: bool = True
    price_uzs: Som = Field(0, description="Shu bo'lim narxi (1 dona)")
    extra_uzs: Som = Field(0, description="Shu bo'lim uchun qo'shimcha xizmat (1 dona), bo'lmasa 0")


class ModelIn(In):
    name: Name
    color: ShortText | None = None
    dtf_price_uzs: Som | None = Field(None, description="DTF — bichuvchining stavkasiga qo'shiladi")
    is_active: bool = True
    parts: list[PartIn] = Field(default_factory=list, max_length=50)
    stages: list[StageIn] = Field(default_factory=list, max_length=8,
                                  description="Berilmagan bosqich o'chirilgan hisoblanadi. Bichuv va upakovka "
                                              "doim yoqilgan.")

    @field_validator("stages")
    @classmethod
    def _unique(cls, v: list[StageIn]) -> list[StageIn]:
        codes = [s.stage for s in v]
        if len(codes) != len(set(codes)):
            raise ValueError("Bosqich takrorlangan")
        return v

    model_config = {"json_schema_extra": {"examples": [{
        "name": "Futbolka oversize", "color": "oq", "dtf_price_uzs": 1500,
        "parts": [{"name": "old", "sort": 1}, {"name": "orqa", "sort": 2}, {"name": "yeng", "sort": 3}],
        "stages": [{"stage": "bichuv", "enabled": True, "price_uzs": 800},
                   {"stage": "overlok", "enabled": True, "price_uzs": 700},
                   {"stage": "tikuv", "enabled": True, "price_uzs": 2000, "extra_uzs": 300},
                   {"stage": "raspa", "enabled": True, "price_uzs": 300},
                   {"stage": "chistka", "enabled": True, "price_uzs": 200},
                   {"stage": "piston", "enabled": False, "price_uzs": 0},
                   {"stage": "dazmol", "enabled": True, "price_uzs": 400},
                   {"stage": "upakovka", "enabled": True, "price_uzs": 300}]}]}}


class ModelPatch(In):
    name: Name | None = None
    color: ShortText | None = None
    dtf_price_uzs: Som | None = None
    is_active: bool | None = None
    parts: list[PartIn] | None = Field(None, max_length=50, description="Berilsa — to'liq almashtiriladi")
    stages: list[StageIn] | None = Field(None, max_length=8, description="Berilgan bosqichlar yangilanadi")


class PartOut(Out):
    id: int
    name: str
    sort: int


class StageOut(Out):
    stage: StageCode
    enabled: bool
    price_uzs: int
    extra_uzs: int
    rate_uzs: int = Field(0, description="Hodimga 1 dona uchun: narx + qo'shimcha xizmat (+ DTF bichuvda)")


class ModelOut(Out):
    id: int
    name: str
    color: str | None
    photo_url: str | None
    thumb_url: str | None
    dtf_price_uzs: int | None
    is_active: bool
    parts: list[PartOut]
    stages: list[StageOut]
    created_at: TkDateTime


def stage_rate(m: Model, stage: str, price_uzs: int, extra_uzs: int) -> int:
    """stavka(s) = narx(s) + shu bo'limning qo'shimcha xizmati (+ DTF, faqat bichuvda)."""
    rate = price_uzs + (extra_uzs or 0)
    if stage == "bichuv":
        rate += m.dtf_price_uzs or 0
    return rate


def model_out(m: Model) -> ModelOut:
    by_stage = {s.stage: s for s in m.stages}
    stages = []
    for code in STAGES:
        s = by_stage.get(code)
        enabled = bool(s and s.enabled)
        price = s.price_uzs if s else 0
        extra = s.extra_uzs if s else 0
        stages.append(StageOut(stage=code, enabled=enabled, price_uzs=price, extra_uzs=extra,
                               rate_uzs=stage_rate(m, code, price, extra) if enabled else 0))
    out = ModelOut.model_validate({**{c: getattr(m, c) for c in (
        "id", "name", "color", "photo_url", "thumb_url", "dtf_price_uzs", "is_active",
        "created_at")}, "parts": [PartOut.model_validate(p) for p in m.parts], "stages": stages})
    return out


def get_model(db: Session, model_id: int, lock: bool = False) -> Model:
    stmt = select(Model).where(Model.id == model_id, Model.deleted_at.is_(None))
    if lock:
        stmt = stmt.with_for_update()
    m = db.scalar(stmt)
    if m is None:
        raise not_found("Model")
    return m


def model_has_works(db: Session, model_id: int) -> bool:
    return bool(db.scalar(select(exists().where(
        StageWork.batch_id == Batch.id, Batch.model_id == model_id, Batch.deleted_at.is_(None),
        StageWork.deleted_at.is_(None)))))


def model_is_used(db: Session, model_id: int) -> bool:
    checks = [
        exists().where(Batch.model_id == model_id, Batch.deleted_at.is_(None)),
        exists().where(StockBalance.model_id == model_id, StockBalance.qty != 0),
        exists().where(SaleItem.model_id == model_id),
        exists().where(IssueItem.model_id == model_id),
        exists().where(SellerPrice.model_id == model_id),
    ]
    return any(db.scalar(select(c)) for c in checks)


def _apply_stages(m: Model, stages: list[StageIn], creating: bool) -> None:
    by_stage = {s.stage: s for s in m.stages}
    given = {s.stage: s for s in stages}
    for code in STAGES:
        s_in = given.get(code)
        if s_in is None:
            if creating:
                m.stages.append(ModelStage(stage=code, enabled=code in ALWAYS_ON, price_uzs=0, extra_uzs=0))
            continue
        if code in ALWAYS_ON and not s_in.enabled:
            raise validation(f"{code} bosqichini o'chirib bo'lmaydi", {"field": "stages"})
        row = by_stage.get(code)
        if row is None:
            m.stages.append(ModelStage(stage=code, enabled=s_in.enabled, price_uzs=s_in.price_uzs,
                                       extra_uzs=s_in.extra_uzs))
        else:
            row.enabled, row.price_uzs, row.extra_uzs = s_in.enabled, s_in.price_uzs, s_in.extra_uzs


@router.get("", response_model=PageOut[ModelOut], summary="Modellar katalogi",
            description="Filtr: is_active, q (nomi/rangi).")
def list_models(pg: Page = Depends(), is_active: bool | None = None, q: str | None = Query(None),
                _: Access = Depends(access("models")), db: Session = Depends(get_db)):
    stmt = select(Model).where(Model.deleted_at.is_(None))
    if is_active is not None:
        stmt = stmt.where(Model.is_active == is_active)
    if q:
        stmt = stmt.where(or_(Model.name.contains(q), Model.color.contains(q)))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Model.name, Model.id).offset(pg.offset).limit(pg.limit)).all()
    return PageOut(items=[model_out(m) for m in rows], total=total)


@router.get("/{model_id}", response_model=ModelOut, summary="Model")
def read_model(model_id: int, _: Access = Depends(access("models")), db: Session = Depends(get_db)):
    return model_out(get_model(db, model_id))


@router.post("", response_model=ModelOut, status_code=201, summary="Model, qismlar va 8 ta bosqich bitta so'rovda")
def create_model(data: ModelIn, acc: Access = Depends(access("models")), db: Session = Depends(get_db)):
    acc.check_write(None)
    m = Model(name=data.name, color=data.color, dtf_price_uzs=data.dtf_price_uzs,
              is_active=data.is_active, created_by=acc.user.id)
    m.parts = [ModelPart(name=p.name, sort=p.sort) for p in data.parts]
    m.stages = []
    _apply_stages(m, data.stages, creating=True)
    db.add(m)
    db.flush()
    after = audit.snap(m, {"stages": {s.stage: [s.enabled, s.price_uzs, s.extra_uzs] for s in m.stages},
                           "parts": [p.name for p in m.parts]})
    audit.log(db, acc.user, "create", "model", m.id, f"Model qo'shdi: {m.name}", after=after)
    db.commit()
    return model_out(m)


@router.patch("/{model_id}", response_model=ModelOut, summary="Modelni tahrirlash",
              description="Narxlarni istalgan vaqtda o'zgartirish mumkin (eski ish haqi o'zgarmaydi — snapshot). "
                          "Bosqichni yoqish/o'chirish faqat model bo'yicha hali ish yozilmagan bo'lsa (409 MODEL_LOCKED).")
def patch_model(model_id: int, data: ModelPatch, acc: Access = Depends(access("models")),
                db: Session = Depends(get_db)):
    acc.check_write(None)
    m = get_model(db, model_id, lock=True)
    fields = data.model_dump(exclude_unset=True)
    for k in ("name", "is_active"):
        if k in fields and fields[k] is None:
            raise validation(f"{k} bo'sh bo'lishi mumkin emas", {"field": k})
    before = audit.snap(m, {"stages": {s.stage: [s.enabled, s.price_uzs, s.extra_uzs] for s in m.stages},
                            "parts": [p.name for p in m.parts]})
    for k in ("name", "color", "dtf_price_uzs", "is_active"):
        if k in fields:
            setattr(m, k, fields[k])
    if data.parts is not None:
        m.parts.clear()
        db.flush()
        m.parts.extend(ModelPart(name=p.name, sort=p.sort) for p in data.parts)
    if data.stages is not None:
        if len({s.stage for s in data.stages}) != len(data.stages):
            raise validation("Bosqich takrorlangan", {"field": "stages"})
        for s in data.stages:
            if s.stage in ALWAYS_ON and not s.enabled:
                raise validation(f"{s.stage} bosqichini o'chirib bo'lmaydi", {"field": "stages"})
        current = {s.stage: s.enabled for s in m.stages}
        toggles = [s for s in data.stages if current.get(s.stage, False) != s.enabled]
        if toggles and model_has_works(db, m.id):
            raise conflict("MODEL_LOCKED", "Bu model bo'yicha ish yozilgan, bosqichlarni yoqish/o'chirish mumkin emas. "
                           "Narxni o'zgartirish mumkin", {"stages": [s.stage for s in toggles]})
        _apply_stages(m, data.stages, creating=False)
    db.flush()
    after = audit.snap(m, {"stages": {s.stage: [s.enabled, s.price_uzs, s.extra_uzs] for s in m.stages},
                           "parts": [p.name for p in m.parts]})
    audit.log(db, acc.user, "update", "model", m.id, f"Modelni tahrirladi: {m.name}", before=before, after=after)
    db.commit()
    db.refresh(m)
    return model_out(m)


@router.delete("/{model_id}", summary="Modelni o'chirish",
               description="Ishlatilgan model o'chirilmaydi — faqat is_active = false qilinadi "
                           "(javobda deactivated: true).")
def delete_model(model_id: int, acc: Access = Depends(access("models")), db: Session = Depends(get_db)):
    acc.check_write(None)
    m = get_model(db, model_id, lock=True)
    before = audit.snap(m)
    if model_is_used(db, m.id):
        m.is_active = False
        audit.log(db, acc.user, "update", "model", m.id, f"Modelni faolsizlantirdi (ishlatilgan): {m.name}",
                  before=before, after=audit.snap(m))
        db.commit()
        return {"ok": True, "deleted": False, "deactivated": True}
    m.deleted_at = now()
    audit.log(db, acc.user, "delete", "model", m.id, f"Modelni o'chirdi: {m.name}", before=before)
    db.commit()
    return {"ok": True, "deleted": True, "deactivated": False}


@router.post("/{model_id}/photo", response_model=ModelOut, summary="Rasm yuklash (multipart, maydon: file)",
             description="Faqat jpg, png, webp; 5 MB gacha. Server 400 px li kichik nusxa yasaydi.")
def upload_photo(model_id: int, file: UploadFile = File(...), acc: Access = Depends(access("models")),
                 db: Session = Depends(get_db)):
    acc.check_write(None)
    m = get_model(db, model_id, lock=True)
    raw = file.file.read(MAX_PHOTO + 1)
    if len(raw) > MAX_PHOTO:
        raise AppError(413, "FILE_TOO_LARGE", "Rasm hajmi 5 MB dan oshmasligi kerak")
    try:
        img = Image.open(io.BytesIO(raw))
        img.verify()
        img = Image.open(io.BytesIO(raw))
        fmt = img.format
    except (UnidentifiedImageError, OSError, SyntaxError):
        raise validation("Fayl rasm emas yoki buzilgan", {"field": "file"}) from None
    if fmt not in FORMATS:
        raise validation("Faqat jpg, png yoki webp ruxsat etiladi", {"field": "file"})
    folder = Path(settings.media_dir) / "models"
    folder.mkdir(parents=True, exist_ok=True)
    name = uuid.uuid4().hex
    (folder / f"{name}.{FORMATS[fmt]}").write_bytes(raw)
    thumb = img.convert("RGB") if img.mode not in ("RGB", "L") else img.copy()
    thumb.thumbnail((400, 400))
    thumb.save(folder / f"{name}_400.jpg", "JPEG", quality=85)
    before = audit.snap(m)
    m.photo_url = f"{settings.media_url}/models/{name}.{FORMATS[fmt]}"
    m.thumb_url = f"{settings.media_url}/models/{name}_400.jpg"
    audit.log(db, acc.user, "update", "model", m.id, f"Model rasmini yukladi: {m.name}", before=before,
              after=audit.snap(m))
    db.commit()
    return model_out(m)
