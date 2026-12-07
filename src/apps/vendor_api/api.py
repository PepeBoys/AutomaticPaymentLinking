import logging
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from fastapi.responses import JSONResponse

from ..money_transfer.constants import (
    BUTTON_NAME,
    CARD_EXTENSION_POINTS,
    CREATE_TRANSFER_BUTTON_NAME,
    LIST_EXTENSION_POINT,
)
from ..money_transfer.dependencies import get_money_transfer_button_service
from ..money_transfer.exceptions import MoneyTransferBaseException
from ..money_transfer.popup_access import issue_popup_token
from ..money_transfer.services.button_service import (
    MoneyTransferButtonService,
    process_selected_in_background,
)
from ..tariffs.constants import FEATURE_MONEY_TRANSFER
from ..tariffs.dependencies import TariffSvcDep
from .dependencies import AuthHeader, get_vendor_activation_service, get_vendor_service
from .schemas import (
    ActivationPayload,
    ActivationResponse,
    DeactivationPayload,
    ButtonPayload,
    VendorEventPayload,
)
from .services import VendorApiService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/moysklad/vendor/1.0/apps")


@router.put("/{app_id}/{account_id}", response_model=ActivationResponse)
async def activate_solution(
    app_id: str,
    account_id: str,
    payload: ActivationPayload,
    authorization: AuthHeader,
    service: VendorApiService = Depends(get_vendor_activation_service),
):
    print(f"[app_id] -> {app_id}")
    print(f"[account_id] -> {account_id}")
    token = _extract_bearer(authorization)
    return await service.activate_app(app_id, account_id, payload, token)


@router.delete("/{app_id}/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
async def deactivate_solution(
    app_id: str,
    account_id: str,
    authorization: AuthHeader,
    payload: DeactivationPayload | None = None,
    service: VendorApiService = Depends(get_vendor_service),
):
    token = _extract_bearer(authorization)
    await service.deactivate_app(
        app_id, account_id, token, cause=payload.cause if payload else None
    )


@router.put("/{app_id}/{account_id}/event", status_code=status.HTTP_202_ACCEPTED)
async def receive_event(
    app_id: str,
    account_id: str,
    payload: VendorEventPayload,
    authorization: AuthHeader,
    service: VendorApiService = Depends(get_vendor_service),
):
    print(f"[app_id] -> {app_id}")
    print(f"[account_id] -> {account_id}")
    print(f"[payload] -> {payload}")
    token = _extract_bearer(authorization)
    service._validate_app_id(app_id)  # type: ignore[attr-defined]
    service._verify_jwt(token)  # type: ignore[attr-defined]
    logger.info(
        "Received vendor event: app=%s account=%s type=%s", app_id, account_id, payload.eventType
    )
    return {"status": "accepted"}


@router.post("/{app_id}/{account_id}/button")
async def handle_button(
    app_id: str,
    account_id: str,
    payload: ButtonPayload,
    authorization: AuthHeader,
    background_tasks: BackgroundTasks,
    tariffs: TariffSvcDep,
    service: VendorApiService = Depends(get_vendor_service),
    transfer_service: MoneyTransferButtonService = Depends(get_money_transfer_button_service),
):
    """Кастомные кнопки перемещения денег."""
    token = _extract_bearer(authorization)
    service._validate_app_id(app_id)  # type: ignore[attr-defined]
    claims = service._verify_jwt(token)  # type: ignore[attr-defined]
    logger.info(
        "Нажатие кнопки: account=%s button=%s point=%s object=%s selected=%d",
        account_id,
        payload.buttonName,
        payload.extensionPoint,
        payload.objectId,
        len(payload.selected or []),
    )

    if payload.buttonName not in (BUTTON_NAME, CREATE_TRANSFER_BUTTON_NAME):
        return _button_error(f"Неизвестная кнопка: {payload.buttonName}")

    if not await tariffs.has_feature(account_id, FEATURE_MONEY_TRANSFER):
        return {
            "action": "showNotification",
            "params": {"text": tariffs.locked_message(FEATURE_MONEY_TRANSFER)},
        }

    if payload.buttonName == CREATE_TRANSFER_BUTTON_NAME:
        await service.consume_request_token(claims)
        if payload.extensionPoint != LIST_EXTENSION_POINT:
            return _button_error("Откройте форму из списка платежей")
        if (payload.user or {}).get("role") != "admin":
            return _button_error("Создавать документы перемещения может администратор аккаунта")
        return JSONResponse(
            headers={"Cache-Control": "no-store"},
            content={
                "action": "showPopup",
                "params": {
                    "popupName": CREATE_TRANSFER_BUTTON_NAME,
                    "popupParameters": {"token": issue_popup_token(account_id, claims["jti"])},
                },
            },
        )

    if payload.extensionPoint in CARD_EXTENSION_POINTS and payload.objectId:
        try:
            return await transfer_service.handle_card(
                account_id,
                CARD_EXTENSION_POINTS[payload.extensionPoint],
                payload.objectId,
            )
        except MoneyTransferBaseException as exc:
            logger.warning("Кнопка: отказ для %s: %s %s", payload.objectId, exc.message, exc.details)
            return _button_error(exc.message)

    if payload.extensionPoint == LIST_EXTENSION_POINT:
        if not payload.selected:
            return _button_error("Выделите платежи, для которых нужен встречный документ")
        async_process_id = str(uuid.uuid4())
        background_tasks.add_task(
            process_selected_in_background, account_id, payload.selected, async_process_id
        )
        return {
            "action": "showNotification",
            "async": True,
            "params": {
                "asyncProcessId": async_process_id,
                "text": "Создание встречных документов запущено",
            },
        }

    return _button_error(f"Кнопка не поддерживается здесь: {payload.extensionPoint}")


def _button_error(message: str) -> JSONResponse:
    return JSONResponse(status_code=400, content={"error": {"errorMessage": message}})


def _extract_bearer(header: str | None) -> str:
    if not header or not header.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authorization header is required",
        )
    return header.split(" ", 1)[1]
