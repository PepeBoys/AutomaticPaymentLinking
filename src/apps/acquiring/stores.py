from uuid import UUID

import httpx


class StoreSelectionError(ValueError):
    pass


async def resolve_store(client: httpx.AsyncClient, store_id: UUID | None) -> str:
    if store_id:
        response = await client.get(f"entity/store/{store_id}")
        if response.status_code == 404:
            raise StoreSelectionError("Выбранный склад не найден")
        if response.raise_for_status().json().get("archived"):
            raise StoreSelectionError("Выбранный склад в архиве")
        return str(store_id)
    response = await client.get("entity/store", params={"limit": 2, "filter": "archived=false"})
    stores = response.raise_for_status().json()["rows"]
    if len(stores) != 1:
        raise StoreSelectionError("Выберите склад для приёмки банковской услуги")
    return stores[0]["id"]
