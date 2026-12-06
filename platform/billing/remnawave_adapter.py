"""Read-back contract for Remnawave v3. No live credentials or write requests.

The transport is supplied by the caller and must authenticate the configured
panel over HTTPS with a restricted read-only token. This adapter does not
provision users or independently verify data-plane connectivity.
"""
from dataclasses import dataclass
from datetime import datetime
import re
from urllib.parse import quote


@dataclass(frozen=True)
class GatewayBinding:
    account_id: str
    user_id: int
    username: str


class GatewayMismatch(ValueError):
    pass


def confirm_panel_entitlement(ledger, binding, revision, now, get_json):
    """Trusted worker only; bindings must come from the server's own database."""
    if (type(binding.user_id) is not int or binding.user_id <= 0
            or not binding.account_id
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", binding.username)):
        raise GatewayMismatch("Invalid gateway binding")
    current = ledger.account_state(binding.account_id)
    if current is None or current.revision != revision or current.expires_at <= now:
        raise GatewayMismatch("No current payable entitlement")
    payload = get_json("/api/users/by-username/" + quote(binding.username, safe=""))
    user = payload.get("response") if isinstance(payload, dict) else None
    if not isinstance(user, dict):
        raise GatewayMismatch("Unexpected panel response")
    if (type(user.get("id")) is not int or user["id"] != binding.user_id
            or user.get("username") != binding.username
            or user.get("status") != "ACTIVE"):
        raise GatewayMismatch("Panel identity or status mismatch")
    expiry = user.get("expireAt")
    if not isinstance(expiry, str):
        raise GatewayMismatch("Missing panel expiration")
    try:
        observed = datetime.fromisoformat(expiry.replace("Z", "+00:00"))
        if observed.tzinfo is None or observed.utcoffset() is None:
            raise ValueError("Missing timezone")
    except ValueError:
        raise GatewayMismatch("Invalid panel expiration") from None
    # Ledger rechecks the revision under lock, including concurrent renewals.
    return ledger.confirm_gateway_activation(binding.account_id, revision, observed, now)
