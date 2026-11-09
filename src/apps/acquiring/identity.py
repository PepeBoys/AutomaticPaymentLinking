from uuid import NAMESPACE_URL, uuid5


def document_identity(account_id: str, payment_id: str, kind: str) -> tuple[str, str]:
    key = str(uuid5(NAMESPACE_URL, f"apl/acquiring/{account_id}/{payment_id}/{kind}"))
    return key, f"apl-acquiring-{key}"


def is_acquiring_document(data: dict) -> bool:
    key = data.get("syncId")
    return bool(key and data.get("externalCode") == f"apl-acquiring-{key}")
