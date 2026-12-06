"""Test-only email recovery challenge model. No SMTP, HTTP or real accounts."""
import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from threading import RLock


@dataclass(frozen=True)
class Challenge:
    account_id: str
    expires_at: datetime


class RecoveryChallenges:
    def __init__(self):
        self._lock = RLock()
        self._challenges = {}
        self._latest = {}

    @staticmethod
    def _digest(token: str) -> bytes:
        return hashlib.sha256(token.encode("ascii")).digest()

    def issue_for_verified_account(self, account_id: str, now: datetime) -> str:
        """Trusted caller only; must resolve verified email and rate-limit first."""
        if not account_id or now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("Invalid challenge request")
        with self._lock:
            old = self._latest.get(account_id)
            if old is not None:
                self._challenges.pop(old, None)
            token = secrets.token_urlsafe(32)
            digest = self._digest(token)
            self._challenges[digest] = Challenge(account_id, now + timedelta(minutes=10))
            self._latest[account_id] = digest
            return token

    def consume(self, token: str, now: datetime) -> str | None:
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("Timezone-aware time required")
        if not isinstance(token, str) or len(token) != 43 or not token.isascii():
            return None
        with self._lock:
            digest = self._digest(token)
            challenge = self._challenges.pop(digest, None)
            if challenge is None:
                return None
            if self._latest.get(challenge.account_id) == digest:
                self._latest.pop(challenge.account_id, None)
            if now >= challenge.expires_at:
                return None
            return challenge.account_id
