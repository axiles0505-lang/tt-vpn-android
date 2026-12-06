"""Isolated renewal state model, not a payment server.

Only an authenticated server-side provider adapter may construct VerifiedPayment
in a future production integration. This module has no HTTP routes or live keys.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from threading import RLock


@dataclass(frozen=True)
class Plan:
    code: str
    days: int
    amount_minor: int
    currency: str = "RUB"


@dataclass(frozen=True)
class Order:
    id: str
    account_id: str
    plan: Plan


@dataclass(frozen=True)
class VerifiedPayment:
    provider_id: str
    order_id: str
    amount_minor: int
    currency: str
    succeeded: bool


@dataclass(frozen=True)
class Renewal:
    expires_at: datetime
    provisioning_pending: bool
    revision: int = 1


class RenewalLedger:
    """In-memory test double; replace with transactional persistent storage."""
    def __init__(self):
        self._lock = RLock()
        self._orders = {}
        self._payments = {}
        self._paid_orders = {}
        self._accounts = {}

    def add_order(self, order: Order):
        if not order.id or not order.account_id or order.plan.days <= 0 or order.plan.amount_minor <= 0:
            raise ValueError("Invalid order")
        with self._lock:
            if order.id in self._orders:
                raise ValueError("Duplicate order")
            self._orders[order.id] = order

    def apply_verified_payment(self, payment: VerifiedPayment, now: datetime):
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("Timezone-aware time required")
        if not payment.succeeded or not payment.provider_id:
            raise ValueError("Payment not confirmed")
        with self._lock:
            order = self._orders.get(payment.order_id)
            if order is None or (payment.amount_minor, payment.currency) != (
                    order.plan.amount_minor, order.plan.currency):
                raise ValueError("Order or amount mismatch")
            previous = self._payments.get(payment.provider_id)
            if previous is not None:
                if previous != payment:
                    raise ValueError("Payment identifier conflict")
                return self._accounts[order.account_id]
            if order.id in self._paid_orders:
                raise ValueError("Order already paid; reconcile duplicate charge")
            current = self._accounts.get(order.account_id)
            base = max(now, current.expires_at) if current else now
            result = Renewal(base + timedelta(days=order.plan.days), True,
                             current.revision + 1 if current else 1)
            self._accounts[order.account_id] = result
            self._payments[payment.provider_id] = payment
            self._paid_orders[order.id] = payment.provider_id
            return result

    def confirm_gateway_activation(self, account_id: str, revision: int,
                                   observed_expiry: datetime, now: datetime):
        """Trusted server-side test hook, never a public client endpoint.

        Future gateway adapter must read back the enabled account and expiry
        from the correct gateway identity before calling. Reject stale work
        after a new payment and do not revive expired access.
        """
        for value in (observed_expiry, now):
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError("Timezone-aware time required")
        with self._lock:
            current = self._accounts.get(account_id)
            if (current is None or revision != current.revision
                    or observed_expiry != current.expires_at
                    or now >= current.expires_at):
                raise ValueError("Gateway confirmation does not match current entitlement")
            if not current.provisioning_pending:
                return current
            result = Renewal(current.expires_at, False, current.revision)
            self._accounts[account_id] = result
            return result

    def account_state(self, account_id: str):
        with self._lock:
            return self._accounts.get(account_id)
