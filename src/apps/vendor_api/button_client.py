"""Завершение асинхронной обработки нажатия на кастомную кнопку (Vendor API МС)."""

import logging

import httpx

from src.core.config import settings

from .middleware import AppUidAccountMiddleware
from .security import create_vendor_jwt

logger = logging.getLogger(__name__)


async def complete_button_process(async_process_id: str, text: str) -> None:
    """Отправить пользователю уведомление об окончании асинхронной обработки.

    Не бросает исключений: при сбое пользователь просто не увидит итоговое
    уведомление, а созданные документы останутся в МС.
    """
    url = (
        f"{AppUidAccountMiddleware.VENDOR_API_BASE}/apps/{settings.ms_app_id}"
        "/button/complete"
    )
    payload = {"asyncProcessId": async_process_id, "notification": {"text": text[:255]}}
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                url,
                json=payload,
                headers={"Authorization": f"Bearer {create_vendor_jwt()}"},
            )
            resp.raise_for_status()
        logger.info("Асинхронная обработка кнопки %s завершена: %s", async_process_id, text)
    except Exception as exc:
        logger.warning(
            "Не удалось завершить асинхронную обработку кнопки %s: %s",
            async_process_id,
            exc,
        )
