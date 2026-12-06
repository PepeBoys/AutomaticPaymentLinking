"""Создание встречного документа при перемещении денег между своими юрлицами/счетами.

Исходящий платёж (РКО) на своё юрлицо → входящий платёж (ПКО) в юрлице-получателе,
и наоборот. Организация и контрагент, а также их счета меняются местами.
"""

import logging
from dataclasses import dataclass
from typing import Any, Dict

from ...ms_auth.services.auth_service import MySkladAuthService
from ..constants import (
    ACCOUNT_DOCUMENT_TYPES,
    COUNTER_DOCUMENT_TYPES,
    DOCUMENT_LABELS,
    OUTGOING_DOCUMENT_TYPES,
    TRANSFER_EXPENSE_ITEM_NAME,
)
from ..exceptions import MoneyTransferNotAllowedError
from ..identity import is_transfer_document
from ..repository import MoneyTransferLinkRepository
from .client import MoneyTransferClient

logger = logging.getLogger(__name__)


@dataclass
class CounterDocumentResult:
    """Итог обработки одного документа."""

    created: bool
    counter_type: str
    counter_id: str
    counter_name: str


class MoneyTransferService:
    def __init__(
        self,
        auth_service: MySkladAuthService,
        links: MoneyTransferLinkRepository,
    ) -> None:
        self._auth_service = auth_service
        self._links = links
        self._client = MoneyTransferClient(auth_service)

    async def create_counter_document(
        self, account_id: str, document_type: str, document_id: str
    ) -> CounterDocumentResult:
        """Создать встречный документ (или вернуть уже созданный).

        Raises:
            MoneyTransferNotAllowedError: документ не является перемещением
                между своими юрлицами/счетами или его тип не поддерживается.
        """
        if document_type not in COUNTER_DOCUMENT_TYPES:
            raise MoneyTransferNotAllowedError(
                "Встречный документ создаётся только для платежей и кассовых ордеров"
            )

        existing = await self._find_existing_counter(account_id, document_id)
        if existing:
            return existing

        source = await self._client.get_document(document_type, document_id)
        if source is None:
            raise MoneyTransferNotAllowedError("Документ не найден в МойСклад")
        if is_transfer_document(source):
            raise MoneyTransferNotAllowedError(
                "Документ создан из формы перемещения. Если второй документ ещё не создан, "
                "повторите отправку той же формы."
            )

        agent_meta = source.get("agent", {}).get("meta", {})
        if agent_meta.get("type") != "organization":
            raise MoneyTransferNotAllowedError(
                "Контрагент документа — не ваше юрлицо. Встречный документ создаётся "
                "только при перемещении денег между своими организациями и счетами."
            )

        counter_type = COUNTER_DOCUMENT_TYPES[document_type]
        payload = await self._build_counter_payload(source, document_type, counter_type)
        counter = await self._client.create_document(counter_type, payload)

        await self._links.save(
            account_id=account_id,
            source_type=document_type,
            source_id=document_id,
            counter_type=counter_type,
            counter_id=counter["id"],
        )
        await self._links.commit()

        logger.info(
            "✓ Создан встречный %s %s к %s %s (account_id=%s)",
            counter_type,
            counter.get("name"),
            document_type,
            source.get("name"),
            account_id,
        )
        return CounterDocumentResult(
            created=True,
            counter_type=counter_type,
            counter_id=counter["id"],
            counter_name=counter.get("name", ""),
        )

    async def _find_existing_counter(
        self, account_id: str, document_id: str
    ) -> CounterDocumentResult | None:
        """Уже созданная пара для документа (нажали в исходном или во встречном).

        Если второй документ пары удалили в МС, связь удаляется и можно
        создать встречный заново.
        """
        link = await self._links.get_by_document(account_id, document_id)
        if not link:
            return None

        if link.source_id == document_id:
            other_type, other_id = link.counter_type, link.counter_id
        else:
            other_type, other_id = link.source_type, link.source_id

        other = await self._client.get_document(other_type, other_id)
        if other is None:
            logger.info(
                "Документ пары %s %s удалён в МС, связь сброшена", other_type, other_id
            )
            await self._links.delete(link)
            await self._links.commit()
            return None

        return CounterDocumentResult(
            created=False,
            counter_type=other_type,
            counter_id=other_id,
            counter_name=other.get("name", ""),
        )

    async def _build_counter_payload(
        self, source: Dict[str, Any], source_type: str, counter_type: str
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "organization": {"meta": source["agent"]["meta"]},
            "agent": {"meta": source["organization"]["meta"]},
            "sum": source.get("sum", 0),
            "moment": source.get("moment"),
            "applicable": source.get("applicable", True),
            "description": (
                f"Встречный документ к: {DOCUMENT_LABELS[source_type]} "
                f"№{source.get('name', '')}"
            ),
        }
        if source.get("paymentPurpose"):
            payload["paymentPurpose"] = source["paymentPurpose"]
        if source.get("project"):
            payload["project"] = {"meta": source["project"]["meta"]}

        # Счета меняются местами вместе с юрлицами (у кассовых ордеров их нет).
        if source_type in ACCOUNT_DOCUMENT_TYPES and counter_type in ACCOUNT_DOCUMENT_TYPES:
            if source.get("agentAccount"):
                payload["organizationAccount"] = {"meta": source["agentAccount"]["meta"]}
            if source.get("organizationAccount"):
                payload["agentAccount"] = {"meta": source["organizationAccount"]["meta"]}

        if counter_type in OUTGOING_DOCUMENT_TYPES:
            item = await self._client.find_expense_item(TRANSFER_EXPENSE_ITEM_NAME)
            if item is None:
                raise MoneyTransferNotAllowedError(
                    f"Не найдена статья расходов «{TRANSFER_EXPENSE_ITEM_NAME}». "
                    "Создайте её в МойСклад и повторите."
                )
            payload["expenseItem"] = {"meta": item["meta"]}

        return payload
