from sqlalchemy import JSON, Column, Index, String, UniqueConstraint

from src.core.models import Base


class MoneyTransferLink(Base):
    """Связь исходного документа перемещения и созданного к нему встречного.

    Нужна, чтобы повторное нажатие кнопки (в любом из двух документов)
    открывало уже созданный встречный документ, а не плодило дубли.
    """

    ms_account_id = Column(String(64), nullable=False, index=True)
    source_type = Column(String(32), nullable=False)
    source_id = Column(String(64), nullable=False)
    counter_type = Column(String(32), nullable=False)
    counter_id = Column(String(64), nullable=False)

    __table_args__ = (
        Index(
            "ix_money_transfer_account_source",
            "ms_account_id",
            "source_id",
            unique=True,
        ),
        Index("ix_money_transfer_account_counter", "ms_account_id", "counter_id"),
    )


class MoneyTransferOperation(Base):
    """Пара документов, создаваемая из одного экземпляра формы."""

    ms_account_id = Column(String(64), nullable=False)
    form_id = Column(String(36), nullable=False)
    request = Column(JSON, nullable=False)
    outgoing_payload = Column(JSON, nullable=False)
    incoming_payload = Column(JSON, nullable=False)
    outgoing_document = Column(JSON)
    incoming_document = Column(JSON)

    __table_args__ = (UniqueConstraint("ms_account_id", "form_id"),)
