"""Rollar va ruxsatlar matritsasi (TZ "Rollar va ruxsatlar" bo'limi).

Rejimlar:
  ALL      — hamma filialda o'qiydi va yozadi
  READ     — hamma filialda faqat o'qiydi
  OWN      — faqat o'z filialida o'qiydi va yozadi
  OWN_READ — o'z filialida yozadi, hamma filialda o'qiydi (bosh manager)
"""
from app.errors import forbidden
from app.models import User

ALL, READ, OWN, OWN_READ = "all", "read", "own", "own_read"

MATRIX: dict[str, dict[str, str]] = {
    "users": {"boss": ALL},
    "raw_materials": {"boss": ALL, "head_manager": READ, "assistant_manager": OWN, "storekeeper": OWN},
    "expenses": {"boss": ALL, "head_manager": READ, "assistant_manager": OWN, "storekeeper": OWN},
    "workers": {"boss": ALL, "head_manager": OWN_READ, "assistant_manager": OWN},
    "models": {"boss": ALL, "head_manager": ALL, "assistant_manager": ALL, "storekeeper": READ, "seller": READ},
    "batches": {"boss": ALL, "head_manager": OWN_READ, "assistant_manager": OWN},
    "stock": {"boss": ALL, "head_manager": READ, "assistant_manager": OWN, "storekeeper": OWN},
    "issues": {"boss": ALL, "assistant_manager": OWN, "storekeeper": OWN},
    "sales": {"boss": ALL, "seller": ALL},
    "payroll": {"boss": ALL, "head_manager": OWN_READ, "assistant_manager": OWN},
    "stats": {"boss": ALL},
}

NO_FILIAL_MSG = "Bu filial ma'lumotlariga ruxsat yo'q"


class Access:
    def __init__(self, user: User, resource: str):
        mode = MATRIX[resource].get(user.role)
        if mode is None:
            raise forbidden()
        self.user = user
        self.resource = resource
        self.mode = mode

    @property
    def can_write_any(self) -> bool:
        return self.mode in (ALL, OWN, OWN_READ)

    def read_filial(self, filial_id: int | None) -> int | None:
        """So'ralgan filial filtrini ruxsatga moslaydi. None = hamma filial."""
        if self.mode in (ALL, READ, OWN_READ):
            return filial_id
        own = self.user.filial_id
        if filial_id is not None and filial_id != own:
            raise forbidden(NO_FILIAL_MSG)
        return own

    def check_read(self, filial_id: int | None) -> None:
        if self.mode in (ALL, READ, OWN_READ):
            return
        if filial_id != self.user.filial_id:
            raise forbidden(NO_FILIAL_MSG)

    def check_write(self, filial_id: int | None) -> None:
        if self.mode == ALL:
            return
        if self.mode == READ:
            raise forbidden("Faqat ko'rish ruxsati bor")
        if filial_id != self.user.filial_id:
            raise forbidden(NO_FILIAL_MSG)


def check_owner(user: User, created_by: int | None) -> None:
    """Yozuvni uni yaratgan foydalanuvchi va boshliq tahrirlaydi/o'chiradi."""
    if user.role != "boss" and created_by != user.id:
        raise forbidden("Bu yozuvni faqat uni kiritgan foydalanuvchi yoki boshliq o'zgartira oladi")
