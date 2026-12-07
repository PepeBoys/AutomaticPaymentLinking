import unittest
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.apps.money_transfer.identity import is_transfer_document
from src.apps.money_transfer.models import MoneyTransferLink, MoneyTransferOperation
from src.apps.money_transfer.services.client import MoneyTransferClient
from src.apps.money_transfer.services.create_transfer import CreateTransferService
from src.apps.money_transfer.schemas import TransferRequest
from src.apps.vendor_api.models import VendorAccount, VendorJwtJti
from src.apps.vendor_api.security import sign_vendor_jwt
from src.core.config import settings
from src.core.database import get_session
from src.core.models import Base
from src.main import app


ACCOUNT, SOURCE, DESTINATION, BANK = (str(UUID(int=n)) for n in range(1, 5))


class FakeMoneyTransferClient:
    def __init__(self):
        self.organizations = {
            key: {
                "id": key, "accountId": ACCOUNT, "name": label,
                "meta": {"href": f"https://example.test/entity/organization/{key}", "type": "organization"},
            }
            for key, label in [(SOURCE, "Отправитель"), (DESTINATION, "Получатель")]
        }
        self.bank = {
            "id": BANK, "accountId": ACCOUNT, "accountNumber": "12345",
            "meta": {"href": f"https://example.test/entity/organization/{SOURCE}/accounts/{BANK}", "type": "account"},
            "currency": {"meta": {"href": "https://example.test/entity/currency/rub"}},
        }
        self.documents = {}
        self.posts = []
        self.lose_response = None

    async def get_entity(self, path):
        if path == f"organization/{SOURCE}/accounts/{BANK}":
            return self.bank
        return self.organizations.get(path.removeprefix("organization/"))

    async def list_entities(self, path):
        return {
            "organization": list(self.organizations.values()),
            f"organization/{SOURCE}/accounts": [self.bank],
            f"organization/{DESTINATION}/accounts": [],
            "currency": [{"meta": self.bank["currency"]["meta"], "default": True}],
        }[path]

    async def find_expense_item(self, name):
        assert name == "Перемещение"
        return {"meta": {"href": "https://example.test/entity/expenseitem/transfer"}}

    async def create_document(self, kind, payload):
        self.posts.append((kind, payload["syncId"]))
        hour = 17 if kind in {"cashout", "paymentout"} else 18
        document = self.documents.setdefault(
            (kind, payload["syncId"]),
            {"moment": f"2026-12-06 {hour}:00:00.000", **payload, "id": str(uuid4()), "name": "00001"},
        )
        if self.lose_response == kind:
            self.lose_response = None
            raise httpx.ReadTimeout("Сохранено, ответ потерян")
        return document


def transfer(source, destination, source_account=None, destination_account=None):
    return {
        "source": {"organization_id": SOURCE, "kind": source, "bank_account_id": source_account},
        "destination": {
            "organization_id": DESTINATION, "kind": destination, "bank_account_id": destination_account,
        },
        "amount": 12345,
    }


class MoneyTransferTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch.object(settings, "tariff_features", {
            "pro-id": {"name": "Pro", "features": ["money_transfer"]},
            "standard-id": {"name": "Стандарт", "features": []},
        }))
        engine = create_async_engine("sqlite+aiosqlite://")
        self.addAsyncCleanup(engine.dispose)
        async with engine.begin() as conn:
            await conn.run_sync(
                Base.metadata.create_all,
                tables=[
                    VendorAccount.__table__, VendorJwtJti.__table__,
                    MoneyTransferOperation.__table__, MoneyTransferLink.__table__,
                ],
            )
        self.sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with self.sessions() as session:
            session.add(VendorAccount(
                account_id=ACCOUNT,
                access_token="test-token",
                base_url="https://example.test/api/remap/1.2",
                tariff_id="pro-id",
            ))
            await session.commit()
        self.remote = FakeMoneyTransferClient()

    async def override_session(self):
        async with self.sessions() as session:
            yield session

    async def test_document_types_and_accounts(self):
        combinations = (
            ("cash", "cash", "cashout", "cashin"),
            ("cash", "bank", "cashout", "paymentin"),
            ("bank", "cash", "paymentout", "cashin"),
            ("bank", "bank", "paymentout", "paymentin"),
        )
        for source, destination, outgoing_type, incoming_type in combinations:
            with self.subTest(source=source, destination=destination):
                source_account = BANK if source == "bank" else None
                async with self.sessions() as session:
                    service = CreateTransferService(ACCOUNT, self.remote, session)
                    result = await service.create(
                        str(uuid4()), TransferRequest(**transfer(source, destination, source_account))
                    )
                outgoing, incoming = (
                    next(row for row in self.remote.documents.values() if row["id"] == result[side]["id"])
                    for side in ("outgoing", "incoming")
                )
                self.assertEqual([kind for kind, _ in self.remote.posts[-2:]], [outgoing_type, incoming_type])
                self.assertEqual(outgoing["organization"], incoming["agent"])
                self.assertEqual(outgoing["agent"], incoming["organization"])
                self.assertEqual(outgoing["sum"], incoming["sum"])
                self.assertEqual(outgoing["sum"], 12345)
                self.assertEqual(outgoing["moment"], incoming["moment"])
                self.assertFalse(outgoing["applicable"])
                self.assertFalse(incoming["applicable"])
                self.assertEqual(outgoing.get("organizationAccount"), {"meta": self.remote.bank["meta"]}
                                 if source_account else None)
                self.assertNotIn("organizationAccount", incoming)
                self.assertEqual(incoming.get("agentAccount"), {"meta": self.remote.bank["meta"]}
                                 if source_account and destination == "bank" else None)
                self.assertTrue(is_transfer_document(outgoing) and is_transfer_document(incoming))
                self.assertIn("expenseItem", outgoing)
                self.assertNotIn("expenseItem", incoming)

    async def test_popup_auth_and_retry_after_second_document_response_lost(self):
        with (
            patch.dict(app.dependency_overrides, {get_session: self.override_session}),
            patch.object(settings, "ms_app_id", "test-app"),
            patch.object(settings, "ms_app_uid", "test-app-uid"),
            patch.object(settings, "ms_vendor_secret_key", "test-vendor-secret"),
            patch("src.apps.money_transfer.api.MoneyTransferClient", return_value=self.remote),
        ):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="https://example.test"
            ) as client:
                button_path = f"/api/moysklad/vendor/1.0/apps/test-app/{ACCOUNT}/button"
                button = {
                    "buttonName": "create-transfer-documents",
                    "extensionPoint": "document.finance.list",
                    "user": {"role": "worker"},
                }
                vendor_headers = {"Authorization": f"Bearer {sign_vendor_jwt()}"}
                self.assertEqual((await client.post(button_path, json=button, headers=vendor_headers)).status_code, 400)
                button["user"]["role"] = "admin"
                vendor_headers = {"Authorization": f"Bearer {sign_vendor_jwt()}"}
                response = await client.post(button_path, json=button, headers=vendor_headers)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual((await client.post(button_path, json=button, headers=vendor_headers)).status_code, 409)
                self.assertEqual(response.json()["action"], "showPopup")
                params = response.json()["params"]
                self.assertEqual(params["popupName"], button["buttonName"])
                popup = await client.get("/money-transfer/popup")
                self.assertIn("Создать документы", popup.text)
                headers = {"Authorization": f"Bearer {params['popupParameters']['token']}"}
                documents = "/api/money-transfer/documents"
                body = transfer("cash", "bank")
                self.assertEqual((await client.post(button_path, json=button, headers=headers)).status_code, 401)
                self.assertEqual((await client.post(documents, json=body, headers=vendor_headers)).status_code, 401)
                response = await client.get(f"/api/money-transfer/organizations/{SOURCE}/accounts", headers=headers)
                self.assertEqual(response.json(), [{"id": BANK, "number": "12345", "bank": None}])
                invalid_account = await client.post(documents, json=transfer("cash", "bank", None, BANK), headers=headers)
                self.assertEqual(invalid_account.status_code, 422)
                self.assertEqual(self.remote.posts, [])

                self.remote.lose_response = "paymentin"
                failed = await client.post(documents, json=body, headers=headers)
                self.assertEqual(failed.status_code, 502)
                first_id = failed.json()["detail"]["outgoing"]["id"]
                self.assertEqual(len(self.remote.documents), 2)

                changed = await client.post(documents, json={**body, "amount": 54321}, headers=headers)
                self.assertEqual(changed.status_code, 422)
                retried = await client.post(documents, json=body, headers=headers)
                self.assertEqual(retried.status_code, 200, retried.text)
                self.assertEqual(retried.json()["outgoing"]["id"], first_id)
                self.assertEqual(len(self.remote.documents), 2)
                self.assertEqual([kind for kind, _ in self.remote.posts], ["cashout", "paymentin", "paymentin"])
                self.assertEqual(self.remote.posts[1], self.remote.posts[2])
                cached = await client.post(documents, json=body, headers=headers)
                self.assertEqual(cached.json(), retried.json())
                self.assertEqual(len(self.remote.posts), 3)

        async with self.sessions() as session:
            link = (await session.scalars(select(MoneyTransferLink))).one()
            self.assertEqual(link.source_id, first_id)
            self.assertEqual(link.counter_id, retried.json()["incoming"]["id"])

    async def test_create_documents_button_in_a_payment_card_creates_only_the_counterpart(self):
        remote = AsyncMock(spec=MoneyTransferClient)
        remote.find_expense_item.return_value = {"meta": {"type": "expenseitem"}}
        source = {
            "organization": {"meta": self.remote.organizations[SOURCE]["meta"]},
            "agent": {"meta": self.remote.organizations[DESTINATION]["meta"]},
            "sum": 12345,
        }
        with (
            patch.dict(app.dependency_overrides, {get_session: self.override_session}),
            patch.object(settings, "ms_app_id", "test-app"),
            patch.object(settings, "ms_vendor_secret_key", "test-vendor-secret"),
            patch("src.apps.money_transfer.services.transfer_service.MoneyTransferClient", return_value=remote),
        ):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="https://example.test"
            ) as client:
                button_path = f"/api/moysklad/vendor/1.0/apps/test-app/{ACCOUNT}/button"
                for document_type, counter_type in (("paymentout", "paymentin"), ("paymentin", "paymentout")):
                    with self.subTest(document_type=document_type):
                        source_id, counter_id = str(uuid4()), str(uuid4())
                        counter = {"id": counter_id, "name": "00002"}
                        remote.get_document.side_effect = [source, counter]
                        remote.create_document.return_value = counter
                        remote.create_document.reset_mock()
                        button = {
                            "buttonName": "create-transfer-documents",
                            "extensionPoint": f"document.{document_type}.edit",
                            "objectId": source_id,
                        }
                        for _ in range(2):
                            response = await client.post(
                                button_path, json=button, headers={"Authorization": f"Bearer {sign_vendor_jwt()}"},
                            )
                            self.assertEqual(response.status_code, 200, response.text)
                            self.assertEqual(response.json()["action"], "navigateTo")
                            self.assertTrue(response.json()["params"]["url"].endswith(
                                f"#{counter_type}/edit?id={counter_id}"
                            ))
                        self.assertEqual(remote.create_document.await_count, 1)
                        created_type, payload = remote.create_document.await_args.args
                        self.assertEqual(created_type, counter_type)
                        self.assertEqual(payload["sum"], source["sum"])
                        self.assertEqual(payload["organization"], source["agent"])
                        self.assertEqual(payload["agent"], source["organization"])

    async def test_buttons_and_open_form_are_locked_after_downgrade(self):
        with (
            patch.dict(app.dependency_overrides, {get_session: self.override_session}),
            patch.object(settings, "ms_app_id", "test-app"),
            patch.object(settings, "ms_app_uid", "test-app-uid"),
            patch.object(settings, "ms_vendor_secret_key", "test-vendor-secret"),
            patch("src.apps.money_transfer.api.MoneyTransferClient", return_value=self.remote),
            patch("src.apps.vendor_api.api.MoneyTransferButtonService.handle_card") as handle_card,
            patch("src.apps.vendor_api.api.process_selected_in_background") as process_selected,
        ):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="https://example.test"
            ) as client:
                button_path = f"/api/moysklad/vendor/1.0/apps/test-app/{ACCOUNT}/button"

                async def click(button):
                    return await client.post(
                        button_path, json=button, headers={"Authorization": f"Bearer {sign_vendor_jwt()}"},
                    )

                open_form = {
                    "buttonName": "create-transfer-documents",
                    "extensionPoint": "document.finance.list",
                    "user": {"role": "admin"},
                }
                old_button_in_card = {
                    "buttonName": "create-counter-payment",
                    "extensionPoint": "document.paymentout.edit",
                    "objectId": SOURCE,
                }
                old_button_in_list = {
                    "buttonName": "create-counter-payment",
                    "extensionPoint": "document.finance.list",
                    "selected": [{"type": "paymentout", "id": SOURCE}],
                }
                response = await click(open_form)
                self.assertEqual(response.json()["action"], "showPopup")
                token = response.json()["params"]["popupParameters"]["token"]
                headers = {"Authorization": f"Bearer {token}"}

                async with self.sessions() as session:
                    account = (await session.scalars(select(VendorAccount))).one()
                    account.tariff_id = "standard-id"
                    await session.commit()

                for button in (open_form, old_button_in_card, old_button_in_list):
                    with self.subTest(button=button["buttonName"], point=button["extensionPoint"]):
                        response = await click(button)
                        self.assertEqual(response.status_code, 200)
                        self.assertEqual(response.json()["action"], "showNotification")
                        self.assertIn("«Pro»", response.json()["params"]["text"])
                response = await client.post(
                    "/api/money-transfer/documents", json=transfer("cash", "bank"), headers=headers,
                )
                self.assertEqual(response.status_code, 403)
                self.assertIn("«Pro»", response.json()["detail"])
                handle_card.assert_not_called()
                process_selected.assert_not_called()
                self.assertEqual(self.remote.posts, [])
