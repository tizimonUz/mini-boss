"""Excel (.xlsx) fayl yaratish ("EXCELГА ЮКЛАШ").

Xavfsizlik: foydalanuvchi kiritgan matn (izoh, mijoz nomi...) `=`, `+`, `-`, `@` bilan boshlansa, Excel uni formula deb
bajarishi mumkin ("formula injection"). Bunday matnlar oldiga `'` qo'yilib, oddiy matn sifatida yoziladi.
"""
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from urllib.parse import quote

from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

_XAVFLI = ("=", "+", "-", "@", "\t", "\r")
_SARLAVHA_FONI = PatternFill("solid", fgColor="2D3748")
_SARLAVHA_SHRIFTI = Font(bold=True, color="FFFFFF")
_JAMI_SHRIFTI = Font(bold=True)


@dataclass
class Varaq:
    """Bitta varaq (sheet): nomi, ustun sarlavhalari, qatorlar, ixtiyoriy jami qatori."""

    nomi: str
    sarlavhalar: list[str]
    qatorlar: list[list] = field(default_factory=list)
    jami: list | None = None
    pul_ustunlari: set[int] = field(default_factory=set)  # 0 dan boshlab: shu ustunlar "1 234 567.00" formatida


def _xavfsiz(v):
    if isinstance(v, str) and v.startswith(_XAVFLI):
        return "'" + v
    if isinstance(v, Decimal):
        return float(v)
    if hasattr(v, "value") and not isinstance(v, (date, datetime)):  # Enum
        return v.value
    return v


def _varaq_yoz(ws, v: Varaq, sarlavha: str | None) -> None:
    ws.title = v.nomi[:31]
    qator = 1
    if sarlavha:
        ws.cell(row=1, column=1, value=_xavfsiz(sarlavha)).font = Font(bold=True, size=13)
        qator = 3
    for i, s in enumerate(v.sarlavhalar, start=1):
        c = ws.cell(row=qator, column=i, value=s)
        c.font, c.fill = _SARLAVHA_SHRIFTI, _SARLAVHA_FONI
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.freeze_panes = ws.cell(row=qator + 1, column=1)

    for r in v.qatorlar + ([v.jami] if v.jami else []):
        qator += 1
        for i, val in enumerate(r, start=1):
            c = ws.cell(row=qator, column=i, value=_xavfsiz(val))
            if (i - 1) in v.pul_ustunlari:
                c.number_format = "#,##0.00"
            elif isinstance(val, date):
                c.number_format = "DD.MM.YYYY"
    if v.jami:
        for c in ws[qator]:
            c.font = _JAMI_SHRIFTI

    for i, s in enumerate(v.sarlavhalar, start=1):
        uzunlik = max([len(str(s))] + [len(str(r[i - 1])) for r in v.qatorlar if i - 1 < len(r) and r[i - 1] is not None])
        ws.column_dimensions[get_column_letter(i)].width = min(max(uzunlik + 2, 8), 45)


def excel_javob(fayl_nomi: str, varaqlar: list[Varaq], sarlavha: str | None = None) -> StreamingResponse:
    wb = Workbook()
    for i, v in enumerate(varaqlar):
        ws = wb.active if i == 0 else wb.create_sheet()
        _varaq_yoz(ws, v, sarlavha if i == 0 else None)
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(fayl_nomi)}"},
    )
