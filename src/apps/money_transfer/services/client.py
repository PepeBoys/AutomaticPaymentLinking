"""Клиент JSON API МойСклад для денежных документов в сыром виде."""

import logging
from typing import Any, Dict, Optional

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from src.core.config import settings

from ...ms_auth.services.auth_service import MySkladAuthService
from ..exceptions import MoneyTransferAPIError

logger = logging.getLogger(__name__)
RETRY_ATTEMPTS = settings.webhook_retry_attempts


class MoneyTransferClient:
    """Чтение/создание денежных документов и поиск статьи расходов."""

    def __init__(self, auth_service: MySkladAuthService) -> None:
        self._auth_service = auth_service
        self._timeout = settings.webhook_timeout

    def _get_base_url(self) -> str:
        try:
            return self._auth_service.get_base_url()
        except Exception as exc:
            raise MoneyTransferAPIError("МойСклад credentials не настроены") from exc

    def _get_headers(self) -> Dict[str, str]:
        auth_header = self._auth_service.get_basic_auth_header()
        if not auth_header:
            raise MoneyTransferAPIError("Невозможно построить Authorization header")

        return {
            **auth_header,
            "Content-Type": "application/json",
            "Accept-Encoding": "gzip",
        }

    async def get_entity(self, path: str, params: dict | None = None) -> dict | None:
        try:
            async with httpx.AsyncClient(
                headers=self._get_headers(), timeout=self._timeout
            ) as client:
                response = await client.get(f"{self._get_base_url()}/entity/{path}", params=params)
                if response.status_code == 404:
                    return None
                return response.raise_for_status().json()
        except httpx.HTTPError as exc:
            raise MoneyTransferAPIError("Не удалось прочитать данные в МойСклад") from exc

    async def list_entities(self, path: str) -> list[dict]:
        rows = []
        limit = 100
        while True:
            page = await self.get_entity(path, {"limit": limit, "offset": len(rows)})
            if page is None:
                return rows
            batch = page["rows"]
            rows.extend(batch)
            if len(batch) < limit:
                return rows

    @retry(
        stop=stop_after_attempt(RETRY_ATTEMPTS),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        reraise=True,
    )
    async def get_document(
        self, entity_type: str, document_id: str
    ) -> Optional[Dict[str, Any]]:
        """Документ в сыром виде или None, если он удалён (404)."""
        try:
            async with httpx.AsyncClient(
                headers=self._get_headers(), timeout=self._timeout
            ) as client:
                url = f"{self._get_base_url()}/entity/{entity_type}/{document_id}"
                resp = await client.get(url)
                if resp.status_code == 404:
                    return None
                resp.raise_for_status()
                return resp.json()
        except httpx.HTTPStatusError as exc:
            raise MoneyTransferAPIError(
                f"Ошибка HTTP при получении {entity_type}",
                details={"status_code": exc.response.status_code, "error": str(exc)},
            ) from exc

    async def create_document(
        self, entity_type: str, payload: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Создать документ. Без ретрая: создание не идемпотентно."""
        try:
            async with httpx.AsyncClient(
                headers=self._get_headers(), timeout=self._timeout
            ) as client:
                url = f"{self._get_base_url()}/entity/{entity_type}"
                resp = await client.post(url, json=payload)
                resp.raise_for_status()
                return resp.json()
        except httpx.HTTPStatusError as exc:
            raise MoneyTransferAPIError(
                f"Ошибка HTTP при создании {entity_type}",
                details={
                    "status_code": exc.response.status_code,
                    "error": str(exc),
                    "response": exc.response.text[:1000],
                },
            ) from exc

    @retry(
        stop=stop_after_attempt(RETRY_ATTEMPTS),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        reraise=True,
    )
    async def find_expense_item(self, name: str) -> Optional[Dict[str, Any]]:
        """Статья расходов по точному имени или None."""
        try:
            async with httpx.AsyncClient(
                headers=self._get_headers(), timeout=self._timeout
            ) as client:
                url = f"{self._get_base_url()}/entity/expenseitem"
                resp = await client.get(url, params={"filter": f"name={name}"})
                resp.raise_for_status()
                rows = resp.json().get("rows", [])
                return next((r for r in rows if r.get("name") == name), None)
        except httpx.HTTPStatusError as exc:
            raise MoneyTransferAPIError(
                "Ошибка HTTP при поиске статьи расходов",
                details={"status_code": exc.response.status_code, "error": str(exc)},
            ) from exc
