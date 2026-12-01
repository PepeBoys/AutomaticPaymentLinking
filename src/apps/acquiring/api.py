from typing import Annotated
from uuid import UUID

import httpx

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.apps.ms_auth.dependencies import AuthSvcDep
from src.core.database import get_session
from src.core.config import settings as app_settings
from src.apps.hooks.services.moysklad_client import MoySkladClient
from src.apps.hooks.services.shared_webhooks import ensure_webhooks_enabled

from .repository import AcquiringRepository
from .rules import AcquiringSettings, Decision, evaluate_payment
from .stores import StoreSelectionError, resolve_store

router = APIRouter()
Session = Annotated[AsyncSession, Depends(get_session)]


def current_account(auth: AuthSvcDep) -> str:
    account_id = auth.get_account_id()
    if not account_id:
        raise HTTPException(401, "Не удалось определить аккаунт")
    return account_id


Account = Annotated[str, Depends(current_account)]


@router.get("/settings")
async def get_settings(account: Account, session: Session) -> AcquiringSettings:
    return await AcquiringRepository(session).get(account)


@router.put("/settings")
async def save_settings(settings: AcquiringSettings, account: Account, auth: AuthSvcDep, session: Session) -> AcquiringSettings:
    if any(rule.enabled for rule in settings.rules):
        if not app_settings.ms_webhook_url:
            raise HTTPException(400, "Сначала настройте адрес вебхука")
        async with httpx.AsyncClient(
            base_url=auth.get_base_url().rstrip("/") + "/",
            headers={**auth.get_basic_auth_header(), "Accept-Encoding": "gzip"},
            timeout=app_settings.webhook_timeout,
        ) as client:
            try:
                for rule in settings.rules:
                    if rule.enabled:
                        rule.store_id = UUID(await resolve_store(client, rule.store_id))
            except StoreSelectionError as exc:
                raise HTTPException(422, str(exc)) from exc
            except httpx.HTTPError as exc:
                raise HTTPException(502, "Не удалось проверить склад в МойСклад") from exc
        result = await ensure_webhooks_enabled(
            MoySkladClient(auth), app_settings.ms_webhook_url, [("paymentin", "CREATE")]
        )
        if result.errors:
            raise HTTPException(502, "Не удалось включить вебхук эквайринга")
    await AcquiringRepository(session).save(account, settings)
    return settings


class PreviewPayment(BaseModel):
    purpose: str | None = None
    net_kopecks: int = Field(gt=0, strict=True)
    settings: AcquiringSettings | None = None


@router.post("/preview")
async def preview(payment: PreviewPayment, account: Account, session: Session) -> Decision:
    settings = payment.settings or await AcquiringRepository(session).get(account)
    return evaluate_payment(settings, payment.purpose, payment.net_kopecks)


@router.get("/options")
async def get_options(auth: AuthSvcDep) -> dict:
    """Справочники выбора в форме эквайринга, только id и названия."""
    result = {}
    async with httpx.AsyncClient(
        base_url=auth.get_base_url().rstrip("/") + "/",
        headers={**auth.get_basic_auth_header(), "Accept-Encoding": "gzip"},
        timeout=app_settings.webhook_timeout,
    ) as client:
        try:
            for key, entity in (("expense_items", "expenseitem"), ("services", "service"), ("stores", "store")):
                rows = []
                offset = 0
                while True:
                    response = await client.get(
                        f"entity/{entity}", params={"limit": 1000, "offset": offset, "filter": "archived=false"}
                    )
                    batch = response.raise_for_status().json()["rows"]
                    rows.extend({"id": item["id"], "name": item["name"]} for item in batch)
                    if len(batch) < 1000:
                        break
                    offset += len(batch)
                result[key] = rows
        except httpx.HTTPError as exc:
            raise HTTPException(502, "Не удалось загрузить справочники МойСклад") from exc
    return result
