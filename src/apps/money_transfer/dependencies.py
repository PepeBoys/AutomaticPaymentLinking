"""Dependency Injection для встречных документов при перемещении денег."""

from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import get_session

from ..ms_auth.dependencies import get_ms_auth_service_for_account
from ..ms_auth.services.auth_service import MySkladAuthService
from .repository import MoneyTransferLinkRepository
from .services.button_service import MoneyTransferButtonService


async def get_money_transfer_button_service(
    auth_service: MySkladAuthService = Depends(get_ms_auth_service_for_account),
    session: AsyncSession = Depends(get_session),
) -> MoneyTransferButtonService:
    return MoneyTransferButtonService(auth_service, MoneyTransferLinkRepository(session))


MoneyTransferButtonSvcDep = Annotated[
    MoneyTransferButtonService, Depends(get_money_transfer_button_service)
]
