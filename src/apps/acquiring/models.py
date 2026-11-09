from sqlalchemy import JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from src.core.models import Base


class AcquiringConfig(Base):
    ms_account_id: Mapped[str] = mapped_column(String(64), unique=True)
    rules: Mapped[list[dict]] = mapped_column(JSON)
