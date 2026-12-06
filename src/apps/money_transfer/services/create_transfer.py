import logging
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..constants import DOCUMENT_LABELS, TRANSFER_EXPENSE_ITEM_NAME
from ..exceptions import MoneyTransferAPIError, MoneyTransferNotAllowedError
from ..identity import transfer_identity
from ..models import MoneyTransferLink, MoneyTransferOperation
from ..schemas import TransferRequest
from .button_service import document_url
from .client import MoneyTransferClient

logger = logging.getLogger(__name__)


class CreateTransferService:
    def __init__(self, account_id: str, client: MoneyTransferClient, session: AsyncSession):
        self.account_id = account_id
        self.client = client
        self.session = session

    async def organizations(self) -> list[dict]:
        rows = await self.client.list_entities("organization")
        return [
            {"id": row["id"], "name": row["name"]}
            for row in rows
            if self._is_own_organization(row)
        ]

    async def accounts(self, organization_id: UUID) -> list[dict]:
        await self._organization(organization_id)
        rows = await self.client.list_entities(f"organization/{organization_id}/accounts")
        return [
            {"id": row["id"], "number": row["accountNumber"], "bank": row.get("bankName")}
            for row in rows
            if row.get("accountId") == self.account_id and not row.get("archived")
        ]

    async def create(self, form_id: str, request: TransferRequest) -> dict:
        lookup = select(MoneyTransferOperation).where(
            MoneyTransferOperation.ms_account_id == self.account_id,
            MoneyTransferOperation.form_id == form_id,
        )
        operation = await self.session.scalar(lookup)
        submitted = request.model_dump(mode="json")
        outgoing_type = "cashout" if request.source.kind == "cash" else "paymentout"
        incoming_type = "cashin" if request.destination.kind == "cash" else "paymentin"
        if operation is None:
            outgoing, incoming = await self._prepare(request, form_id, outgoing_type, incoming_type)
            await self.session.execute(
                insert(MoneyTransferOperation)
                .values(
                    ms_account_id=self.account_id,
                    form_id=form_id,
                    request=submitted,
                    outgoing_payload=outgoing,
                    incoming_payload=incoming,
                )
                .on_conflict_do_nothing(index_elements=["ms_account_id", "form_id"])
            )
            await self.session.commit()
            operation = (await self.session.scalars(lookup)).one()
        if operation.request != submitted:
            raise MoneyTransferNotAllowedError(
                "Эта форма уже отправлена с другими данными. Откройте новую форму для другого перевода."
            )

        if not operation.outgoing_document:
            operation.outgoing_document = await self._create_once(outgoing_type, operation.outgoing_payload)
            operation.incoming_payload = {
                **operation.incoming_payload,
                "moment": operation.outgoing_document["moment"],
            }
            await self.session.commit()
        if not operation.incoming_document:
            try:
                operation.incoming_document = await self._create_once(
                    incoming_type, operation.incoming_payload
                )
            except MoneyTransferAPIError as exc:
                raise MoneyTransferAPIError(
                    "Расходный документ сохранён. Повторите отправку, чтобы получить второй документ.",
                    {"outgoing": operation.outgoing_document},
                ) from exc
            await self.session.execute(
                insert(MoneyTransferLink)
                .values(
                    ms_account_id=self.account_id,
                    source_type=outgoing_type,
                    source_id=operation.outgoing_document["id"],
                    counter_type=incoming_type,
                    counter_id=operation.incoming_document["id"],
                )
                .on_conflict_do_nothing(index_elements=["ms_account_id", "source_id"])
            )
            await self.session.commit()
            logger.info("Созданы документы перемещения: account=%s form=%s", self.account_id, form_id)
        return {"outgoing": operation.outgoing_document, "incoming": operation.incoming_document}

    async def _prepare(
        self, request: TransferRequest, form_id: str, outgoing_type: str, incoming_type: str
    ) -> tuple[dict, dict]:
        source_id = request.source.organization_id
        destination_id = request.destination.organization_id
        source = await self._organization(source_id)
        destination = source if source_id == destination_id else await self._organization(destination_id)
        source_account = await self._bank_account(source_id, request.source.bank_account_id)
        destination_account = await self._bank_account(
            destination_id, request.destination.bank_account_id
        )
        await self._validate_currency(source_account, destination_account)
        item = await self.client.find_expense_item(TRANSFER_EXPENSE_ITEM_NAME)
        if item is None:
            raise MoneyTransferNotAllowedError("В МойСклад не найдена статья расходов «Перемещение».")

        common = {
            "sum": request.amount,
            "applicable": False,
            "description": f"Перемещение средств: {source['name']} → {destination['name']}",
        }
        source_ref, destination_ref = {"meta": source["meta"]}, {"meta": destination["meta"]}
        outgoing = {
            **common, **transfer_identity(self.account_id, form_id, outgoing_type),
            "organization": source_ref, "agent": destination_ref, "expenseItem": {"meta": item["meta"]},
        }
        incoming = {
            **common, **transfer_identity(self.account_id, form_id, incoming_type),
            "organization": destination_ref, "agent": source_ref,
        }
        if request.source.kind == "bank":
            self._set_bank_accounts(outgoing, source_account, destination_account)
        if request.destination.kind == "bank":
            self._set_bank_accounts(incoming, destination_account, source_account)
        return outgoing, incoming

    async def _organization(self, organization_id: UUID) -> dict:
        row = await self.client.get_entity(f"organization/{organization_id}")
        if not row or row.get("id") != str(organization_id) or not self._is_own_organization(row):
            raise MoneyTransferNotAllowedError("Выберите действующее юрлицо этого аккаунта.")
        return row

    def _is_own_organization(self, row: dict) -> bool:
        return row.get("accountId") == self.account_id and not row.get("archived")

    async def _bank_account(self, organization_id: UUID, account_id: UUID | None) -> dict | None:
        if account_id is None:
            return None
        row = await self.client.get_entity(f"organization/{organization_id}/accounts/{account_id}")
        if (
            not row or row.get("id") != str(account_id)
            or row.get("accountId") != self.account_id or row.get("archived")
        ):
            raise MoneyTransferNotAllowedError("Выбранный расчётный счёт недоступен у этого юрлица.")
        return row

    async def _validate_currency(self, *accounts: dict | None) -> None:
        currencies = {
            (account.get("currency") or {}).get("meta", {}).get("href")
            for account in accounts if account
        } - {None}
        if currencies:
            rows = await self.client.list_entities("currency")
            accounting_currency = next((row["meta"]["href"] for row in rows if row.get("default")), None)
            if currencies != {accounting_currency}:
                raise MoneyTransferNotAllowedError(
                    "Выберите расчётные счета в валюте учёта. В форме указывается одна сумма для двух документов."
                )

    @staticmethod
    def _set_bank_accounts(payload: dict, own: dict | None, other: dict | None) -> None:
        if own:
            payload["organizationAccount"] = {"meta": own["meta"]}
        if other:
            payload["agentAccount"] = {"meta": other["meta"]}

    async def _create_once(self, entity_type: str, payload: dict) -> dict:
        sync_id = payload["syncId"]
        # Повторный POST с тем же syncId возвращает уже созданный документ.
        try:
            row = await self.client.create_document(entity_type, payload)
            document_id = str(UUID(row["id"]))
            moment = row["moment"]
        except (MoneyTransferAPIError, httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            logger.warning(
                "МойСклад не подтвердил создание %s: account=%s syncId=%s",
                entity_type, self.account_id, sync_id, exc_info=True,
            )
            raise MoneyTransferAPIError(
                f"МойСклад не подтвердил создание документа «{DOCUMENT_LABELS[entity_type]}». "
                "Повторите отправку этой формы."
            ) from exc
        return {
            "id": document_id, "label": DOCUMENT_LABELS[entity_type], "number": row.get("name", ""),
            "url": document_url(entity_type, document_id), "moment": moment,
        }
