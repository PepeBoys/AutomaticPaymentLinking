from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.apps.ms_auth.dependencies import AuthSvcDep
from src.core.database import get_session

from .repository import AcquiringRepository
from .rules import AcquiringSettings, Decision, evaluate_payment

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
async def save_settings(settings: AcquiringSettings, account: Account, session: Session) -> AcquiringSettings:
    await AcquiringRepository(session).save(account, settings)
    return settings


class PreviewPayment(BaseModel):
    purpose: str | None = None
    net_kopecks: int = Field(gt=0, strict=True)


@router.post("/preview")
async def preview(payment: PreviewPayment, account: Account, session: Session) -> Decision:
    settings = await AcquiringRepository(session).get(account)
    return evaluate_payment(settings, payment.purpose, payment.net_kopecks)
