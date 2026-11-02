"""Репозиторий связей «исходный документ → встречный»."""

from typing import Optional

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import MoneyTransferLink


class MoneyTransferLinkRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_document(
        self, account_id: str, document_id: str
    ) -> Optional[MoneyTransferLink]:
        """Связь, в которой документ участвует как исходный или как встречный."""
        stmt = select(MoneyTransferLink).where(
            MoneyTransferLink.ms_account_id == account_id,
            or_(
                MoneyTransferLink.source_id == document_id,
                MoneyTransferLink.counter_id == document_id,
            ),
        )
        result = await self._session.execute(stmt)
        return result.scalars().first()

    async def save(
        self,
        *,
        account_id: str,
        source_type: str,
        source_id: str,
        counter_type: str,
        counter_id: str,
    ) -> MoneyTransferLink:
        link = MoneyTransferLink(
            ms_account_id=account_id,
            source_type=source_type,
            source_id=source_id,
            counter_type=counter_type,
            counter_id=counter_id,
        )
        self._session.add(link)
        await self._session.flush()
        return link

    async def delete(self, link: MoneyTransferLink) -> None:
        await self._session.delete(link)
        await self._session.flush()

    async def commit(self) -> None:
        await self._session.commit()
