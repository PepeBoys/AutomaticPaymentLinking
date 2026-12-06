from uuid import NAMESPACE_URL, uuid5


def transfer_identity(account_id: str, form_id: str, entity_type: str) -> dict[str, str]:
    sync_id = str(uuid5(NAMESPACE_URL, f"apl/money-transfer/{account_id}/{form_id}/{entity_type}"))
    return {"syncId": sync_id, "externalCode": f"apl-transfer-{sync_id}"}


def is_transfer_document(data: dict) -> bool:
    sync_id = data.get("syncId")
    return bool(sync_id and data.get("externalCode") == f"apl-transfer-{sync_id}")
