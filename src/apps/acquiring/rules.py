from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, field_validator


def normalize(text: str) -> str:
    return " ".join(text.casefold().split())


Phrase = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]
Percent = Annotated[Decimal, Field(gt=0, lt=100, max_digits=6, decimal_places=4)]


class AcquiringRule(BaseModel):
    name: Phrase
    enabled: bool = False
    phrases: list[Phrase] = Field(min_length=1, max_length=10)
    commission_percent: Percent
    expense_item_id: UUID
    service_id: UUID
    store_id: UUID | None = None

    @field_validator("phrases")
    @classmethod
    def unique_phrases(cls, values: list[str]) -> list[str]:
        if len({normalize(value) for value in values}) != len(values):
            raise ValueError("Фразы внутри правила должны различаться")
        return values

    def matches(self, normalized_purpose: str) -> bool:
        return any(normalize(phrase) in normalized_purpose for phrase in self.phrases)


class AcquiringSettings(BaseModel):
    rules: list[AcquiringRule] = Field(max_length=50)

    @field_validator("rules")
    @classmethod
    def unique_names(cls, rules: list[AcquiringRule]) -> list[AcquiringRule]:
        if len({normalize(rule.name) for rule in rules}) != len(rules):
            raise ValueError("Названия правил должны различаться")
        return rules


class Decision(BaseModel):
    status: Literal["matched", "no_match", "ambiguous", "zero_commission"]
    rule: AcquiringRule | None = None
    commission_kopecks: int | None = None


def evaluate_payment(settings: AcquiringSettings, purpose: str | None, net_kopecks: int) -> Decision:
    """Рассчитать удержанную комиссию из суммы, поступившей после удержания."""
    if net_kopecks <= 0:
        raise ValueError("Сумма поступления должна быть положительной")
    text = normalize(purpose or "")
    matches = [rule for rule in settings.rules if rule.enabled and rule.matches(text)]
    if not matches:
        return Decision(status="no_match")
    if len(matches) > 1:
        return Decision(status="ambiguous")
    rule = matches[0]
    percent = rule.commission_percent
    amount = (net_kopecks * percent / (100 - percent)).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return Decision(
        status="matched" if amount else "zero_commission",
        rule=rule,
        commission_kopecks=int(amount),
    )
