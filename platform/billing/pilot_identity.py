"""Pure input validation shared by pilot and storefront; no storage or catalogue imports."""
from hashlib import sha256
import hmac
import json
import re
from urllib.parse import parse_qsl


def telegram_user(value):
    if type(value) is not int or not 0 < value < 2**52:
        raise ValueError("Invalid user")
    return value


def unique_object(items):
    values = dict(items)
    if len(values) != len(items):
        raise ValueError("Duplicate field")
    return values


def verify_init_data(raw, bot_secret, now):
    if (not isinstance(raw, str) or not 1 <= len(raw) <= 8192 or not raw.isascii()
            or re.search(r"%(?![0-9a-fA-F]{2})", raw)
            or not isinstance(bot_secret, bytes) or len(bot_secret) < 16):
        raise ValueError("Invalid launch data")
    fields = unique_object(parse_qsl(raw, keep_blank_values=True, strict_parsing=True,
                                     max_num_fields=32, errors="strict"))
    signature = fields.pop("hash", "")
    if (not re.fullmatch(r"[a-f0-9]{64}", signature)
            or any(not re.fullmatch(r"[a-z0-9_]+", k) or "\n" in v or "\r" in v
                   for k, v in fields.items())):
        raise ValueError("Malformed launch")
    data = "\n".join(f"{k}={fields[k]}" for k in sorted(fields)).encode()
    secret = hmac.digest(b"WebAppData", bot_secret, "sha256")
    if not hmac.compare_digest(hmac.digest(secret, data, "sha256").hex(), signature):
        raise ValueError("Untrusted launch")
    date = fields.get("auth_date", "")
    if not re.fullmatch(r"[0-9]{1,12}", date) or not 0 <= int(now.timestamp()) - int(date) < 300:
        raise ValueError("Expired launch")
    user = json.loads(fields.get("user", "{}"), object_pairs_hook=unique_object)
    if not isinstance(user, dict) or user.get("is_bot", False) is not False:
        raise ValueError("User required")
    return telegram_user(user.get("id")), sha256(data).digest()
