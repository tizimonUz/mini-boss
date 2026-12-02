"""Bosh sahifalar (panel), hisobotlar va Excel ("EXCELГА ЮКЛАШ").

Ruxsatlar (ruxsatlar_fastapi.md 4.1, 4.2, 4.9):
| Endpoint                                   | bos | admin                     | sotuvchi        | tikuvchi |
|--------------------------------------------|-----|---------------------------|-----------------|----------|
| /panel/bos (pul bilan analitika)           | ✅  | ❌                        | ❌              | ❌       |
| /panel/admin (boshqaruvchi ham)            | ✅  | ✅ hamma bo'lim, summa bilan | ❌           | ❌       |
| /panel/sotuvchi                            | —   | —                         | ✅ o'z sotuvi   | ❌       |
| /hisobotlar/ishlab-chiqarish               | ✅  | ✅ o'z bo'limlari, summasiz | ❌            | ❌       |
| /hisobotlar/sotuv, /hisobotlar/mato        | ✅  | ❌                        | ❌              | ❌       |
| Hamma Excel yuklab olishlar                | ✅  | ❌                        | ❌              | ❌       |

Tikuvchi analitikani umuman ko'rmaydi: faqat /men/ish-yozuvlari va /men/oylik.
Har bir Excel yuklab olish audit jurnaliga "eksport" bo'lib yoziladi.
"""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Buyurtma, Foydalanuvchi, IshYozuvi, OylikDavri
from app.models.enums import NAZORATCHILAR, AuditAmal, BuyurtmaHolat, DavrHolat, Rol
from app.schemas.hisobotlar import (
    AdminPanel,
    BosPanel,
    IshlabChiqarishHisobot,
    MatoHisobot,
    SotuvchiPanel,
    SotuvHisobot,
)
from app.services.audit import audit_yoz
from app.services.buyurtma import royxat_chiqar
from app.services.hisobot import (
    bolimlar_boyicha,
    davr_tekshir,
    ishlab_chiqarish,
    mato_hisoboti,
    sotuv_hisoboti,
    sotuv_qisqa,
)
from app.services.ombor import qoldiq_royxati
from app.services.oylik import hisob_qatorlari, qayta_hisobla, yopiq_davrda_emas
from app.utils.deps import rol_kerak, ruxsatli_bolimlar
from app.utils.excel import Varaq, excel_javob
from app.utils.security import bugun

router = APIRouter(tags=["Hisobotlar"])

faqat_bos = rol_kerak(Rol.bos)


def _davr(dan: date | None, gacha: date | None) -> tuple[date, date]:
    """Berilmasa: joriy oyning 1-kunidan bugungacha."""
    gacha = gacha or bugun()
    dan = dan or gacha.replace(day=1)
    davr_tekshir(dan, gacha)
    return dan, gacha


async def _eksport_yoz(db: AsyncSession, request: Request, f: Foydalanuvchi, hisobot: str, **qoshimcha) -> None:
    audit_yoz(db, AuditAmal.eksport, f.id, jadval=hisobot, yangi=qoshimcha,
              ip=request.client.host if request.client else None)
    await db.commit()


# =====================================================================
# Bosh sahifalar
# =====================================================================

@router.get("/panel/bos", response_model=BosPanel)
async def bos_panel(sana: date | None = None, _: Foydalanuvchi = Depends(faqat_bos), db: AsyncSession = Depends(get_db)):
    """"Бичув 220, Аверлок 190...", "Заказ 340/1000, 34%", "Сотувга 90"."""
    sana = sana or bugun()
    bolimlar = await bolimlar_boyicha(db, sana, sana, pul=True)
    buyurtmalar = await royxat_chiqar(db, list((await db.execute(
        select(Buyurtma)
        .where(Buyurtma.holat.in_([BuyurtmaHolat.yangi, BuyurtmaHolat.jarayonda]))
        .order_by(Buyurtma.muddat.is_(None), Buyurtma.muddat)
    )).scalars()))
    narxsiz = await db.scalar(
        select(func.count()).where(IshYozuvi.narx == 0, IshYozuvi.ochirilgan.is_(None), yopiq_davrda_emas(IshYozuvi.sana))
    )
    return BosPanel(
        sana=sana,
        bolimlar=bolimlar,
        jami_dona=sum(b["dona"] for b in bolimlar),
        buyurtmalar=buyurtmalar,
        kechikkan_buyurtmalar=sum(1 for b in buyurtmalar if b.kechikkan),
        sotuv=await sotuv_qisqa(db, sana, sana, pul=True),
        tayyor_mahsulot_omborda=sum(r["qoldiq"] for r in await qoldiq_royxati(db) if r["qoldiq"] > 0),
        narxsiz_ish_yozuvlari=int(narxsiz or 0),
    )


@router.get("/panel/admin", response_model=AdminPanel, response_model_exclude_none=True)
async def admin_panel(f: Foydalanuvchi = Depends(rol_kerak(Rol.bos, Rol.admin, Rol.boshqaruvchi)),
                      db: AsyncSession = Depends(get_db)):
    """"Бугун ёзганларим: 6 ёзув · 180 дона" va bo'limlarning bugungi ishi.
    admin: hamma bo'limlar, summa bilan (boshqaruvchilar kesimi: /ish-yozuvlari/yozuvchilar);
    boshqaruvchi: faqat o'z bo'limlari, summasiz."""
    b = bugun()
    n, d = (await db.execute(
        select(func.count(IshYozuvi.id), func.coalesce(func.sum(IshYozuvi.soni), 0))
        .where(IshYozuvi.yozgan_id == f.id, IshYozuvi.sana == b, IshYozuvi.ochirilgan.is_(None))
    )).one()
    return AdminPanel(
        sana=b, yozuvlar_soni=int(n), jami_dona=int(d),
        bolimlar=await bolimlar_boyicha(db, b, b, await ruxsatli_bolimlar(db, f), pul=f.rol in NAZORATCHILAR),
    )


@router.get("/panel/sotuvchi", response_model=SotuvchiPanel, response_model_exclude_none=True)
async def sotuvchi_panel(f: Foydalanuvchi = Depends(rol_kerak(Rol.sotuvchi)), db: AsyncSession = Depends(get_db)):
    """Bugun o'zi nechta mahsulot bergani (narxsiz)."""
    b = bugun()
    return SotuvchiPanel(sana=b, sotuv=await sotuv_qisqa(db, b, b, bergan_id=f.id, pul=False))


# =====================================================================
# Hisobotlar (JSON)
# =====================================================================

@router.get("/hisobotlar/ishlab-chiqarish", response_model=IshlabChiqarishHisobot, response_model_exclude_none=True)
async def ishlab_chiqarish_hisoboti(
    dan: date | None = None,
    gacha: date | None = None,
    f: Foydalanuvchi = Depends(rol_kerak(Rol.bos, Rol.admin, Rol.boshqaruvchi)),
    db: AsyncSession = Depends(get_db),
):
    """Bo'limlar, ishchilar va kunlar bo'yicha necha dona. admin: hammasi, summa bilan; boshqaruvchi: o'z bo'limlari, summasiz."""
    dan, gacha = _davr(dan, gacha)
    return await ishlab_chiqarish(db, dan, gacha, await ruxsatli_bolimlar(db, f), pul=f.rol in NAZORATCHILAR)


@router.get("/hisobotlar/sotuv", response_model=SotuvHisobot)
async def sotuv_hisobot(dan: date | None = None, gacha: date | None = None,
                        _: Foydalanuvchi = Depends(faqat_bos), db: AsyncSession = Depends(get_db)):
    dan, gacha = _davr(dan, gacha)
    return await sotuv_hisoboti(db, dan, gacha)


@router.get("/hisobotlar/mato", response_model=MatoHisobot)
async def mato_hisobot(dan: date | None = None, gacha: date | None = None,
                       _: Foydalanuvchi = Depends(faqat_bos), db: AsyncSession = Depends(get_db)):
    dan, gacha = _davr(dan, gacha)
    return await mato_hisoboti(db, dan, gacha)


# =====================================================================
# Excel (faqat bos)
# =====================================================================

def _davr_matni(dan: date, gacha: date) -> str:
    return f"{dan:%d.%m.%Y} – {gacha:%d.%m.%Y}"


@router.get("/hisobotlar/ishlab-chiqarish/excel")
async def ishlab_chiqarish_excel(request: Request, dan: date | None = None, gacha: date | None = None,
                                 f: Foydalanuvchi = Depends(faqat_bos), db: AsyncSession = Depends(get_db)):
    dan, gacha = _davr(dan, gacha)
    h = await ishlab_chiqarish(db, dan, gacha, None, pul=True)
    await _eksport_yoz(db, request, f, "hisobot_ishlab_chiqarish", dan=dan, gacha=gacha)
    return excel_javob(
        f"ishlab_chiqarish_{dan}_{gacha}.xlsx",
        [
            Varaq("Бўлимлар", ["Бўлим", "Дона", "Ишчилар", "Ишбай summa"],
                  [[b["nomi"], b["dona"], b["ishchilar_soni"], b["summa"]] for b in h["bolimlar"]],
                  jami=["ЖАМИ", h["jami_dona"], None, h["jami_summa"]], pul_ustunlari={3}),
            Varaq("Ишчилар", ["Ф.И.О.", "Дона", "Ишбай summa"],
                  [[i["fio"], i["dona"], i["summa"]] for i in h["ishchilar"]], pul_ustunlari={2}),
            Varaq("Кунлик", ["Сана", "Бўлим", "Дона"], [[k["sana"], k["nomi"], k["dona"]] for k in h["kunlik"]]),
        ],
        sarlavha=f"Ишлаб чиқариш ҳисоботи: {_davr_matni(dan, gacha)}",
    )


@router.get("/hisobotlar/sotuv/excel")
async def sotuv_excel(request: Request, dan: date | None = None, gacha: date | None = None,
                      f: Foydalanuvchi = Depends(faqat_bos), db: AsyncSession = Depends(get_db)):
    dan, gacha = _davr(dan, gacha)
    h = await sotuv_hisoboti(db, dan, gacha)
    await _eksport_yoz(db, request, f, "hisobot_sotuv", dan=dan, gacha=gacha)
    guruh = lambda rows: [[r["nomi"], r["sotuvlar_soni"], r["dona"], r["summa"]] for r in rows]  # noqa: E731
    return excel_javob(
        f"sotuv_{dan}_{gacha}.xlsx",
        [
            Varaq("Кунлик", ["Сана", "Сотувлар", "Дона", "Сумма"],
                  [[k["sana"], k["sotuvlar_soni"], k["dona"], k["summa"]] for k in h["kunlik"]],
                  jami=["ЖАМИ", None, h["jami_dona"], h["jami_summa"]], pul_ustunlari={3}),
            Varaq("Мижозлар", ["Мижоз", "Сотувлар", "Дона", "Сумма"], guruh(h["mijozlar"]), pul_ustunlari={3}),
            Varaq("Моделлар", ["Модел", "Сотувлар", "Дона", "Сумма"], guruh(h["modellar"]), pul_ustunlari={3}),
        ],
        sarlavha=f"Сотув ҳисоботи: {_davr_matni(dan, gacha)}"
                 + (f" (нархсиз сотувлар: {h['narxsiz_sotuvlar']} та)" if h["narxsiz_sotuvlar"] else ""),
    )


@router.get("/hisobotlar/mato/excel")
async def mato_excel(request: Request, dan: date | None = None, gacha: date | None = None,
                     f: Foydalanuvchi = Depends(faqat_bos), db: AsyncSession = Depends(get_db)):
    dan, gacha = _davr(dan, gacha)
    h = await mato_hisoboti(db, dan, gacha)
    await _eksport_yoz(db, request, f, "hisobot_mato", dan=dan, gacha=gacha)
    return excel_javob(
        f"mato_{dan}_{gacha}.xlsx",
        [Varaq("Мато", ["Мато", "Ўлчов", "Кирим", "Кирим суммаси", "Бичувга", "Брак", "Тузатиш", "Ҳозирги қолдиқ"],
               [[m["nomi"], m["olchov"], m["kirim"], m["kirim_summa"], m["bichuvga"], m["brak"], m["tuzatish"],
                 m["hozirgi_qoldiq"]] for m in h["matolar"]],
               jami=["ЖАМИ", None, None, h["jami_kirim_summa"]], pul_ustunlari={3})],
        sarlavha=f"Мато ҳисоботи: {_davr_matni(dan, gacha)}",
    )


@router.get("/oylik/davrlar/{did}/excel", tags=["Oylik"])
async def oylik_excel(did: int, request: Request, f: Foydalanuvchi = Depends(faqat_bos), db: AsyncSession = Depends(get_db)):
    """Ойлик ekranidagi "EXCELГА ЮКЛАШ"."""
    d = await db.get(OylikDavri, did)
    if d is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ойлик даври топилмади")
    if d.holat == DavrHolat.ochiq:
        await qayta_hisobla(db, d)
    qatorlar = await hisob_qatorlari(db, d)
    await _eksport_yoz(db, request, f, "oylik_davrlari", davr_id=d.id)
    jami = lambda k: sum(getattr(q, k) for q in qatorlar)  # noqa: E731
    return excel_javob(
        f"oylik_{d.boshlanish}_{d.tugash}.xlsx",
        [Varaq("Ойлик",
               ["Ф.И.О.", "Тури", "Дона", "Ҳисобланган", "Бонус", "Жарима", "Жами", "Тўланган", "Қолдиқ", "Изоҳ"],
               [[q.fio, "ишбай" if q.hisob_turi == "ishbay" else "белгиланган", q.jami_soni, q.hisoblangan, q.bonus,
                 q.jarima, q.jami_summa, q.tolangan, q.qoldiq, q.izoh] for q in qatorlar],
               jami=["ЖАМИ", None, jami("jami_soni"), jami("hisoblangan"), jami("bonus"), jami("jarima"),
                     jami("jami_summa"), jami("tolangan"), jami("qoldiq"), None],
               pul_ustunlari={3, 4, 5, 6, 7, 8})],
        sarlavha=f"Ойлик: {_davr_matni(d.boshlanish, d.tugash)} ({'ёпилган' if d.holat == DavrHolat.yopiq else 'очиқ'})",
    )
