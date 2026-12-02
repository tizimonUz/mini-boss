"""Bir nechta routerda ishlatiladigan umumiy tekshiruvlar."""
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession


async def faol_bormi(db: AsyncSession, jadval, id_: int | None, nom: str) -> None:
    """id berilgan bo'lsa, shunday yozuv bor va `faol = 1` ekanini tekshiradi. Aks holda 400."""
    if id_ is None:
        return
    x = await db.get(jadval, id_)
    if x is None or not x.faol:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Бундай фаол {nom} йўқ")
