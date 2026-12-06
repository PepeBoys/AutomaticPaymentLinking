import hmac
from uuid import NAMESPACE_URL, UUID, uuid5

from src.apps.vendor_api.security import JwtVerificationError, sign_vendor_jwt, verify_vendor_jwt
from src.core.config import settings


PURPOSE = "money-transfer-popup"
POPUP_PATH = "/money-transfer/popup"
POPUP_API_PREFIX = "/api/money-transfer/"


def _popup_secret() -> str:
    if not settings.ms_vendor_secret_key:
        raise JwtVerificationError("MS vendor secret key is not configured")
    return hmac.digest(
        settings.ms_vendor_secret_key.encode(),
        f"apl/{settings.ms_app_id}/{PURPOSE}/v1".encode(),
        "sha256",
    ).hex()


def issue_popup_token(account_id: str, vendor_jti: str) -> str:
    form_id = uuid5(NAMESPACE_URL, f"apl/{PURPOSE}/{account_id}/{vendor_jti}")
    return sign_vendor_jwt(
        {"purpose": PURPOSE, "account": account_id, "form": str(form_id)},
        expires_in=1800,
        secret_override=_popup_secret(),
    )


def read_popup_token(token: str) -> tuple[str, str]:
    claims = verify_vendor_jwt(token, secret_override=_popup_secret())
    if claims.get("purpose") != PURPOSE or claims.get("sub") != settings.ms_app_uid:
        raise JwtVerificationError("Token is not for the transfer popup")
    try:
        return str(UUID(claims["account"])), str(UUID(claims["form"]))
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise JwtVerificationError("Invalid transfer popup claims") from exc
