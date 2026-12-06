"""Оформление комиссии по входящему платежу. Все суммы API — в копейках."""

import logging
from decimal import Decimal
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from src.apps.ms_auth.services.auth_service import MySkladAuthService
from src.apps.money_transfer.identity import is_transfer_document
from src.core.config import settings

from .identity import document_identity
from .models import AcquiringOperation
from .repository import AcquiringRepository
from .rules import AcquiringSettings, evaluate_payment
from .stores import resolve_store

logger = logging.getLogger(__name__)


def entity_ref(base: str, entity: str, entity_id: str | UUID) -> dict:
    return {"meta": {
        "href": f"{base}/entity/{entity}/{entity_id}",
        "type": entity,
        "mediaType": "application/json",
    }}


class AcquiringHandler:
    def __init__(self, auth: MySkladAuthService, repository: AcquiringRepository):
        self.auth = auth
        self.repository = repository

    async def handle(self, account_id: str, href: str) -> None:
        base = self.auth.get_base_url().rstrip("/")
        payment_id = str(UUID(href.rsplit("/", 1)[-1]))
        if account_id != self.auth.get_account_id() or href != f"{base}/entity/paymentin/{payment_id}":
            raise ValueError("Событие платежа не соответствует аккаунту или адресу API")

        session = self.repository.session
        lookup = select(AcquiringOperation).where(
            AcquiringOperation.account_id == account_id,
            AcquiringOperation.payment_id == payment_id,
        )
        operation = await session.scalar(lookup)
        if operation and operation.paymentout_id:
            return
        config = await self.repository.get(account_id)
        if not operation and not any(rule.enabled for rule in config.rules):
            return
        headers = {**self.auth.get_basic_auth_header(), "Accept-Encoding": "gzip"}
        async with httpx.AsyncClient(base_url=base + "/", headers=headers,
                                     timeout=settings.webhook_timeout) as client:
            if not operation:
                payloads = await self._prepare_documents(client, base, account_id, payment_id, config)
                if payloads is None:
                    return
                supply, outgoing = payloads
                # Фиксируем параметры до первого внешнего POST. При конкурентной доставке
                # оба обработчика используют одну запись и те же syncId в МойСклад.
                await session.execute(insert(AcquiringOperation).values(
                    account_id=account_id, payment_id=payment_id,
                    supply_payload=supply, paymentout_payload=outgoing,
                ).on_conflict_do_nothing(index_elements=["account_id", "payment_id"]))
                await session.commit()
                operation = (await session.scalars(lookup)).one()

            if not operation.supply_id:
                operation.supply_id = await self._create_once(client, operation, "supply", operation.supply_payload)
                await session.commit()
            outgoing = dict(operation.paymentout_payload, operations=[
                {**entity_ref(base, "supply", operation.supply_id), "linkedSum": operation.paymentout_payload["sum"]}
            ])
            operation.paymentout_id = await self._create_once(client, operation, "paymentout", outgoing)
            await session.commit()
            logger.info("Эквайринг: платёж %s, приёмка %s, исходящий %s",
                        payment_id, operation.supply_id, operation.paymentout_id)

    @staticmethod
    async def _prepare_documents(client: httpx.AsyncClient, base: str, account_id: str,
                                 payment_id: str, config: AcquiringSettings) -> tuple[dict, dict] | None:
        response = await client.get(f"entity/paymentin/{payment_id}")
        payment = response.raise_for_status().json()
        if is_transfer_document(payment) or payment["accountId"] != account_id or payment["sum"] <= 0:
            return None
        net = Decimal(str(payment["sum"]))
        if net != net.to_integral_value():
            raise ValueError("Сумма платежа содержит дробные копейки")
        decision = evaluate_payment(config, payment.get("paymentPurpose"), int(net))
        if decision.status != "matched":
            if decision.status != "no_match":
                logger.warning("Эквайринг: платёж %s пропущен (%s)", payment_id, decision.status)
            return None
        rule = decision.rule
        amount = decision.commission_kopecks
        store = str(rule.store_id) if rule.store_id else await resolve_store(client, None)
        common = {key: payment[key] for key in ("organization", "agent", "moment", "rate", "applicable")
                  if key in payment}
        common["description"] = f"Комиссия по входящему платежу №{payment['name']}"
        supply = {
            **common,
            "store": entity_ref(base, "store", store),
            "positions": [{"quantity": 1, "price": amount,
                           "assortment": entity_ref(base, "service", rule.service_id)}],
        }
        outgoing = {**common, "sum": amount,
                    "expenseItem": entity_ref(base, "expenseitem", rule.expense_item_id)}
        for key in ("organizationAccount", "agentAccount"):
            if payment.get(key):
                outgoing[key] = payment[key]
        return supply, outgoing

    @staticmethod
    async def _create_once(client: httpx.AsyncClient, operation: AcquiringOperation, kind: str, payload: dict) -> str:
        key, code = document_identity(operation.account_id, operation.payment_id, kind)
        path = f"entity/{kind}"
        # После таймаута документ мог сохраниться до записи его id в SQLite.
        async def existing():
            response = await client.get(path, params={"filter": f"externalCode={code}"})
            rows = response.raise_for_status().json()["rows"]
            if rows and (len(rows) != 1 or rows[0].get("syncId") != key):
                raise ValueError("Конфликт внешнего кода документа эквайринга")
            return rows[0]["id"] if rows else None

        found = await existing()
        if found:
            return found
        response = await client.post(path, json=dict(payload, syncId=key, externalCode=code))
        if response.is_error:
            found = await existing()
            if found:
                return found
            logger.warning("Эквайринг: создание %s для %s: %s", kind, operation.payment_id,
                           response.text[:600])
        return response.raise_for_status().json()["id"]
