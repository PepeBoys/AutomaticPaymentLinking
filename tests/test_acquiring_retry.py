import json
import unittest
from uuid import UUID

import httpx

from src.apps.acquiring.models import AcquiringOperation
from src.apps.acquiring.processing import AcquiringHandler


class LostResponseTest(unittest.IsolatedAsyncioTestCase):
    async def test_retry_after_bank_document_saved_but_response_lost(self):
        remote = []
        operation = AcquiringOperation(account_id=str(UUID(int=1)), payment_id=str(UUID(int=2)))

        def transport(request):
            if request.method == "GET":
                code = request.url.params["filter"].removeprefix("externalCode=")
                return httpx.Response(200, json={"rows": [d for d in remote if d["externalCode"] == code]})
            document = json.loads(request.content)
            remote.append({**document, "id": str(UUID(int=3))})
            raise httpx.ReadTimeout("МойСклад сохранил документ, но ответ потерялся")

        async with httpx.AsyncClient(base_url="https://example.test/",
                                     transport=httpx.MockTransport(transport)) as client:
            with self.assertRaises(httpx.ReadTimeout):
                await AcquiringHandler._create_once(client, operation, "paymentout", {"sum": 200000})
            recovered = await AcquiringHandler._create_once(client, operation, "paymentout", {"sum": 200000})
            self.assertEqual(recovered, remote[0]["id"])
            self.assertEqual(len(remote), 1)
