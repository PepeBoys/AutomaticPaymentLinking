from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class TransferSide(BaseModel):
    model_config = ConfigDict(extra="forbid")

    organization_id: UUID
    kind: Literal["cash", "bank"]
    bank_account_id: UUID | None = None

    @model_validator(mode="after")
    def validate_cash(self):
        if self.kind == "cash" and self.bank_account_id:
            raise ValueError("Для кассы нельзя указать расчётный счёт")
        return self


class TransferRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: TransferSide
    destination: TransferSide
    amount: int = Field(strict=True, gt=0, le=9_007_199_254_740_991)

    @model_validator(mode="after")
    def validate_sides(self):
        if self.source == self.destination:
            raise ValueError("Выберите разные стороны перемещения")
        return self
