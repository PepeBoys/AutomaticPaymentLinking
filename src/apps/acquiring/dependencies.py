from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.apps.ms_auth.dependencies import AuthSvcDep
from src.core.database import get_session

from .processing import AcquiringHandler
from .repository import AcquiringRepository


def get_handler(auth: AuthSvcDep, session: AsyncSession = Depends(get_session)) -> AcquiringHandler:
    return AcquiringHandler(auth, AcquiringRepository(session))


AcquiringHandlerDep = Annotated[AcquiringHandler, Depends(get_handler)]
