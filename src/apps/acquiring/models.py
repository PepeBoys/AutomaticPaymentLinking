from sqlalchemy import JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.core.models import Base


class AcquiringConfig(Base):
    ms_account_id: Mapped[str] = mapped_column(String(64), unique=True)
    rules: Mapped[list[dict]] = mapped_column(JSON)


class AcquiringOperation(Base):
    """Данные для продолжения после сбоя, даже если пользователь изменил правило."""

    __table_args__ = (UniqueConstraint("account_id", "payment_id"),)
    account_id: Mapped[str] = mapped_column(String(64))
    payment_id: Mapped[str] = mapped_column(String(36))
    supply_payload: Mapped[dict] = mapped_column(JSON)
    paymentout_payload: Mapped[dict] = mapped_column(JSON)
    supply_id: Mapped[str | None] = mapped_column(String(36))
    paymentout_id: Mapped[str | None] = mapped_column(String(36))
