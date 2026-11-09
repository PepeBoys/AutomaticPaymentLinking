from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .models import AcquiringConfig
from .rules import AcquiringSettings


class AcquiringRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get(self, account_id: str) -> AcquiringSettings:
        rules = await self.session.scalar(
            select(AcquiringConfig.rules).where(AcquiringConfig.ms_account_id == account_id)
        )
        return AcquiringSettings(rules=rules or [])

    async def save(self, account_id: str, settings: AcquiringSettings) -> None:
        rules = settings.model_dump(mode="json")["rules"]
        statement = insert(AcquiringConfig).values(ms_account_id=account_id, rules=rules)
        await self.session.execute(statement.on_conflict_do_update(
            index_elements=[AcquiringConfig.ms_account_id], set_={"rules": rules}
        ))
        await self.session.commit()
