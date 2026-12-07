"""Обработка кастомной кнопки «Создать встречный документ»."""

import logging
from collections import Counter

from src.core.config import settings
from src.core.database import async_session_maker

from ...ms_auth.services.auth_service import MySkladAuthService, build_ms_auth_service
from ...tariffs.constants import FEATURE_MONEY_TRANSFER
from ...tariffs.service import TariffService
from ...vendor_api.button_client import complete_button_process
from ...vendor_api.repository import VendorAccountRepository
from ...vendor_api.schemas import ButtonSelectedItem
from ..constants import COUNTER_DOCUMENT_TYPES, DOCUMENT_LABELS, MS_APP_URL
from ..exceptions import MoneyTransferBaseException, MoneyTransferNotAllowedError
from ..repository import MoneyTransferLinkRepository
from .transfer_service import MoneyTransferService

logger = logging.getLogger(__name__)


def document_url(document_type: str, document_id: str) -> str:
    return f"{MS_APP_URL}#{document_type}/edit?id={document_id}"


class MoneyTransferButtonService:
    def __init__(
        self, auth_service: MySkladAuthService, links: MoneyTransferLinkRepository
    ) -> None:
        self._transfers = MoneyTransferService(auth_service, links)

    async def handle_card(self, account_id: str, document_type: str, document_id: str) -> dict:
        """Кнопка в карточке: создать (или найти) встречный документ и открыть его.

        Raises:
            MoneyTransferBaseException: текст ошибки показывается пользователю.
        """
        result = await self._transfers.create_counter_document(
            account_id, document_type, document_id
        )
        return {
            "action": "navigateTo",
            "params": {"url": document_url(result.counter_type, result.counter_id)},
        }

    async def process_selected(
        self, account_id: str, selected: list[ButtonSelectedItem]
    ) -> str:
        """Кнопка в списке платежей: обработать выделенные документы, вернуть итог."""
        stats: Counter = Counter()
        for item in selected:
            if item.type not in COUNTER_DOCUMENT_TYPES:
                stats["skipped"] += 1
                continue
            try:
                result = await self._transfers.create_counter_document(
                    account_id, item.type, item.id
                )
                stats["created" if result.created else "existing"] += 1
            except MoneyTransferNotAllowedError:
                stats["skipped"] += 1
            except MoneyTransferBaseException as exc:
                stats["failed"] += 1
                logger.warning(
                    "Не удалось создать встречный к %s %s: %s %s",
                    DOCUMENT_LABELS.get(item.type, item.type),
                    item.id,
                    exc.message,
                    exc.details,
                )

        parts = [f"создано {stats['created']}"]
        if stats["existing"]:
            parts.append(f"уже были {stats['existing']}")
        if stats["skipped"]:
            parts.append(f"пропущено {stats['skipped']} (не перемещения)")
        if stats["failed"]:
            parts.append(f"ошибок {stats['failed']}")
        return "Встречные документы: " + ", ".join(parts)


async def process_selected_in_background(
    account_id: str, selected: list[ButtonSelectedItem], async_process_id: str
) -> None:
    """Фоновая обработка списка: своя сессия БД и auth (запрос уже завершён)."""
    try:
        async with async_session_maker() as session:
            account = await VendorAccountRepository(session).get_by_account_id(account_id)
            tariffs = TariffService(session)
            if not account or not account.is_active or not account.access_token:
                text = "Решение не активировано на аккаунте, документы не созданы"
            elif not await tariffs.has_feature(account_id, FEATURE_MONEY_TRANSFER):
                text = tariffs.locked_message(FEATURE_MONEY_TRANSFER)
            else:
                auth_service = build_ms_auth_service()
                auth_service.set_access_token(
                    account.access_token,
                    base_url=settings.ms_base_url,
                    account_id=account_id,
                )
                service = MoneyTransferButtonService(
                    auth_service, MoneyTransferLinkRepository(session)
                )
                text = await service.process_selected(account_id, selected)
    except Exception:
        logger.exception("Ошибка фоновой обработки кнопки %s", async_process_id)
        text = "Ошибка при создании встречных документов, повторите позже"

    logger.info("Итог кнопки в списке (account_id=%s): %s", account_id, text)
    await complete_button_process(async_process_id, text)
