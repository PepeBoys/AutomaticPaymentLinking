import logging
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from src.apps.ms_auth.dependencies import get_ms_auth_service_for_account
from src.apps.tariffs.constants import FEATURE_MONEY_TRANSFER
from src.apps.tariffs.dependencies import TariffSvcDep
from src.apps.vendor_api.security import JwtVerificationError
from src.core.database import get_session

from .exceptions import MoneyTransferAPIError, MoneyTransferNotAllowedError
from .popup_access import POPUP_API_PREFIX, POPUP_PATH, read_popup_token
from .schemas import TransferRequest
from .services.client import MoneyTransferClient
from .services.create_transfer import CreateTransferService

logger = logging.getLogger(__name__)
router = APIRouter(tags=["money_transfer"])
template = Path(__file__).resolve().parents[2] / "templates" / "money_transfer_popup.html"


@router.get(POPUP_PATH, include_in_schema=False)
async def popup() -> FileResponse:
    return FileResponse(
        template,
        media_type="text/html",
        headers={
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": (
                "frame-ancestors https://online.moysklad.ru; "
                "default-src 'self'; base-uri 'none'; form-action 'none'"
            ),
        },
    )


async def _transfer_context(
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
    tariffs: TariffSvcDep,
    authorization: Annotated[str | None, Header()] = None,
) -> tuple[CreateTransferService, str]:
    scheme, _, token = (authorization or "").partition(" ")
    try:
        if scheme.lower() != "bearer":
            raise JwtVerificationError("Missing popup token")
        account_id, form_id = read_popup_token(token)
    except JwtVerificationError as exc:
        raise HTTPException(401, "Откройте форму заново из списка платежей в МойСклад.") from exc
    response.headers["Cache-Control"] = "no-store"
    auth = await get_ms_auth_service_for_account(account_id, session)
    if not await tariffs.has_feature(account_id, FEATURE_MONEY_TRANSFER):
        raise HTTPException(403, tariffs.locked_message(FEATURE_MONEY_TRANSFER))
    return CreateTransferService(account_id, MoneyTransferClient(auth), session), form_id


TransferContext = Annotated[tuple[CreateTransferService, str], Depends(_transfer_context)]


def _upstream_error(exc: MoneyTransferAPIError) -> HTTPException:
    logger.warning("Ошибка работы с МойСклад при перемещении средств: %s", exc, exc_info=True)
    return HTTPException(502, {"message": exc.message, **exc.details})


@router.get(f"{POPUP_API_PREFIX}organizations")
async def organizations(context: TransferContext) -> list[dict]:
    service, _ = context
    try:
        return await service.organizations()
    except MoneyTransferAPIError as exc:
        raise _upstream_error(exc) from exc


@router.get(f"{POPUP_API_PREFIX}organizations/{{organization_id}}/accounts")
async def accounts(organization_id: UUID, context: TransferContext) -> list[dict]:
    service, _ = context
    try:
        return await service.accounts(organization_id)
    except MoneyTransferNotAllowedError as exc:
        raise HTTPException(422, exc.message) from exc
    except MoneyTransferAPIError as exc:
        raise _upstream_error(exc) from exc


@router.post(f"{POPUP_API_PREFIX}documents")
async def create_documents(request: TransferRequest, context: TransferContext) -> dict:
    service, form_id = context
    try:
        return await service.create(form_id, request)
    except MoneyTransferNotAllowedError as exc:
        raise HTTPException(422, exc.message) from exc
    except MoneyTransferAPIError as exc:
        raise _upstream_error(exc) from exc
