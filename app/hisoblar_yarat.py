"""Hisoblarni yaratish/yangilash (2026-12-02 tuzilmasi) va `hisoblar.txt` ga yozish.

Ishga tushirish:  .venv\\Scripts\\python -m app.hisoblar_yarat

Tuzilma:
    1 bos            — boshliq, to'liq ruxsat
    1 admin          — asosiy ish boshqaruvchi: 2 ta boshqaruvchining ishini kuzatadi va tuzatadi
    2 boshqaruvchi   — oddiy ish boshqaruvchi: o'z bo'limiga ish yozadi
    1 sotuvchi       — sotuv
    tikuvchi         — ilovaga KIRMAYDI (login yo'q), faqat xodim sifatida

- Har bir hisob telefon raqami bo'yicha topiladi: bor bo'lsa roli/ismi to'g'rilanadi, yo'q bo'lsa yaratiladi.
- Hammasiga YANGI tasodifiy parol beriladi (eski sessiyalar yopiladi) va `hisoblar.txt` to'liq qayta yoziladi.
- Boshqaruvchilar "Тикув" bo'limiga biriktiriladi (keyin bos ilovadan o'zgartiradi).
"""
import asyncio
import secrets
from datetime import datetime
from pathlib import Path

from sqlalchemy import delete, select, update

from app.database import SessionLocal, engine
from app.models import Bolim, BoshqaruvchiBolim, Foydalanuvchi, KirishSessiyasi
from app.models.enums import Rol
from app.utils.security import hozir, parol_hash

FAYL = Path(__file__).resolve().parent.parent / "hisoblar.txt"

RUXSATLAR = {
    Rol.bos: [
        "Hamma narsa: xodimlar (qo'shish, parol tiklash, bloklash, bo'lim biriktirish), bo'limlar,",
        "ishbay narxlar, oylik va to'lovlar, sotuv narxlari va tushum, buyurtmalar,",
        "hisobotlar, Excel, analitika, audit jurnali.",
    ],
    Rol.admin: [
        "2 ta boshqaruvchining ishini kuzatadi va tuzatadi:",
        "- hamma bo'limlar bo'yicha ish yozuvlari, NARX va SUMMA bilan",
        "- kim (qaysi boshqaruvchi) bugun qancha yozgani (kunlik)",
        "- xato yozuvni tuzatish/o'chirish (kim yozgan bo'lsa ham, istalgan sana), o'zi ham ish yozadi",
        "- ishbay narxlarni ko'radi (o'zgartirmaydi), ishlab chiqarish hisoboti summa bilan",
        "- mato ombori: kirim, bichuvga, brak; hamma harakatlarni ko'radi va tuzatadi",
        "- sotuvga berish (narxsiz), buyurtmalarni ko'rish",
        "YO'Q: oylik, sotuv narxi/tushumi, xodim qo'shish, Excel, audit jurnali.",
    ],
    Rol.boshqaruvchi: [
        "- o'ziga biriktirilgan bo'limga ish yozadi (faqat bugungi sana bilan)",
        "- o'zi yozganini faqat o'sha kuni tuzatadi/o'chiradi",
        "- mato ombori: kirim, bichuvga, brak (bugungi), faqat o'zi yozganlarini ko'radi",
        "- sotuvga berish (narxsiz), buyurtmalarni ko'rish",
        "YO'Q: narx va summalar, boshqa bo'limlar, oylik, analitika.",
    ],
    Rol.sotuvchi: [
        "- tayyor mahsulot qoldig'ini ko'radi (omborda nima bor)",
        "- mijozlar: ko'rish, yangi qo'shish",
        "- sotuv: mahsulot, miqdor, izoh (narxsiz); o'z bugungi sotuvini tuzatadi",
        "- buyurtmalarni ko'rish, o'z oyligini ko'rish",
        "YO'Q: narx, ish yozish, mato ombori, analitika.",
    ],
}
NOMLAR = {
    Rol.bos: "BOS (boshliq) — to'liq ruxsat",
    Rol.admin: "ADMIN (asosiy ish boshqaruvchi)",
    Rol.boshqaruvchi: "BOSHQARUVCHI (oddiy ish boshqaruvchi)",
    Rol.sotuvchi: "SOTUVCHI",
}

HISOBLAR = [
    # (rol, F.I.O., telefon)
    (Rol.bos, "Бос", "+998900000001"),
    (Rol.admin, "Асосий бошқарувчи", "+998900000002"),
    (Rol.boshqaruvchi, "Бошқарувчи 1", "+998900000005"),
    (Rol.boshqaruvchi, "Бошқарувчи 2", "+998900000006"),
    (Rol.sotuvchi, "Сотувчи", "+998900000003"),
]

# O'xshash belgilar (0/O, 1/l/I) olib tashlangan: telefonda terish oson bo'lsin
_BELGILAR = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789"


def yangi_parol(uzunlik: int = 10) -> str:
    return "".join(secrets.choice(_BELGILAR) for _ in range(uzunlik))


async def main() -> None:
    bloklar: list[str] = []
    async with SessionLocal() as db:
        bolim = (await db.execute(select(Bolim).where(Bolim.nomi == "Тикув"))).scalar_one_or_none()
        if bolim is None:
            bolim = Bolim(nomi="Тикув", tartib=1)
            db.add(bolim)
            await db.flush()

        bos_id: int | None = None
        for i, (rol, fio, tel) in enumerate(HISOBLAR):
            parol = yangi_parol()
            f = (await db.execute(select(Foydalanuvchi).where(Foydalanuvchi.telefon == tel))).scalar_one_or_none()
            if f is None:
                f = Foydalanuvchi(fio=fio, telefon=tel, rol=rol, parol_hash=parol_hash(parol), yaratgan_id=bos_id)
                db.add(f)
                await db.flush()
                holat = "yaratildi"
            else:
                f.fio, f.rol, f.faol = fio, rol, True
                f.parol_hash = parol_hash(parol)
                f.xato_urinishlar, f.bloklangan_gacha = 0, None
                f.bolim_id = None
                f.belgilangan_oylik = f.belgilangan_oylik if rol == Rol.sotuvchi else None
                await db.execute(  # yangi parol: eski qurilmalardan chiqariladi
                    update(KirishSessiyasi)
                    .where(KirishSessiyasi.foydalanuvchi_id == f.id, KirishSessiyasi.bekor_qilingan.is_(None))
                    .values(bekor_qilingan=hozir())
                )
                holat = "yangilandi"
            if rol == Rol.bos:
                bos_id = f.id
            await db.execute(delete(BoshqaruvchiBolim).where(BoshqaruvchiBolim.boshqaruvchi_id == f.id))
            if rol == Rol.boshqaruvchi:
                db.add(BoshqaruvchiBolim(boshqaruvchi_id=f.id, bolim_id=bolim.id))
            print(f"{rol.value:12} {tel}: {holat}")

            sarlavha = NOMLAR[rol] + (f" — {fio}" if rol == Rol.boshqaruvchi else "")
            qism = [sarlavha, f"  login (telefon): {tel}", f"  parol:           {parol}", "  Ruxsatlar:"]
            qism += [f"    {q}" for q in RUXSATLAR[rol]]
            if rol == Rol.boshqaruvchi:
                qism.append(f"    Biriktirilgan bo'lim: {bolim.nomi} (bos o'zgartira oladi)")
            bloklar.append("\n".join(qism))

        tikuvchilar = (await db.execute(
            select(Foydalanuvchi.fio).where(Foydalanuvchi.rol == Rol.tikuvchi, Foydalanuvchi.faol.is_(True))
        )).scalars().all()
        await db.commit()

    matn = [
        "mini BOSS · hisoblar",
        f"Yaratilgan: {datetime.now():%Y-%m-%d %H:%M}",
        "",
        "DIQQAT: bu faylda ochiq parollar bor.",
        "Parollarni egalariga bergach, faylni o'chiring. Hech kimga yubormang.",
        "Har bir xodim birinchi kirishda o'z parolini o'zgartirgani yaxshi (Profil → Parol).",
        "Parolni unutgan xodimga bos yangisini beradi.",
        "",
        "=" * 70,
        ("\n" + "-" * 70 + "\n").join(bloklar),
        "=" * 70,
        "",
        "TIKUVCHILAR — ilovaga KIRMAYDI (login va parol yo'q).",
        "  Ularni bos qo'shadi (ism + bo'lim). Boshqaruvchi ularga ish yozadi, bos oylik hisoblaydi.",
        f"  Hozir bazada: {', '.join(tikuvchilar) if tikuvchilar else 'yo`q'}",
        "",
    ]
    FAYL.write_text("\n".join(matn), encoding="utf-8")
    print(f"\nLogin, parol va ruxsatlar shu faylga yozildi: {FAYL}")


async def _ishga_tushir() -> None:
    try:
        await main()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(_ishga_tushir())
