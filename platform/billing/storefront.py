"""Private checkout domain. No provider clients or externally accessible callbacks."""
from dataclasses import dataclass
from datetime import datetime, timedelta
import re
import secrets
import sqlite3

from renewal import Plan, VerifiedPayment, validate_receipt
from sqlite_ledger import utc, write_one
from subscription_api import subscription_snapshot

# Illustrative, non-recurring periods. RUB in kopecks, XTR in whole Stars.
CATALOG = {
    "web": (Plan("d30", 30, 29900), Plan("d90", 90, 74900), Plan("d365", 365, 239900)),
    "mini": (Plan("d30", 30, 200, "XTR"), Plan("d90", 90, 500, "XTR"),
             Plan("d365", 365, 1600, "XTR")),
}


def telegram_user(value):
    if type(value) is not int or not 0 < value < 2**52:
        raise ValueError("Invalid user")
    return value


@dataclass(frozen=True)
class Buyer:
    """Constructed only by the trusted session resolver."""
    account: str
    tg_id: int | None = None

    def __post_init__(self):
        if not isinstance(self.account, str) or not self.account.strip():
            raise ValueError("Missing identity")
        if self.tg_id is not None:
            telegram_user(self.tg_id)

    @property
    def channel(self):
        return "web" if self.tg_id is None else "mini"


@dataclass(frozen=True)
class Ticket:
    id: str
    buyer: Buyer
    plan: Plan
    until: datetime
    revision: int
    paid: bool
    approval: str | None


class Store:
    def __init__(self, ledger, clock):
        self.ledger, self.clock = ledger, clock
        with ledger.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS checkouts_v1 (
                id TEXT PRIMARY KEY NOT NULL REFERENCES orders(id),
                account TEXT NOT NULL, request TEXT NOT NULL, tg_id INTEGER,
                code TEXT NOT NULL, until TEXT NOT NULL, revision INTEGER NOT NULL,
                approval TEXT UNIQUE, UNIQUE (account, request))""")

            db.execute("""CREATE TABLE IF NOT EXISTS checkout_review (
                charge TEXT NOT NULL, kind TEXT NOT NULL,
                order_id TEXT NOT NULL REFERENCES checkouts_v1(id),
                received TEXT NOT NULL, PRIMARY KEY(charge,kind,order_id))""")

    @staticmethod
    def _ticket(db, order_id):
        if not isinstance(order_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{32}", order_id):
            raise ValueError("Invalid order")
        row = db.execute("""SELECT o.account, c.tg_id, c.code, o.days, o.amount, o.currency,
                    c.until, c.revision, p.id, c.approval
            FROM checkouts_v1 c JOIN orders o ON c.id=o.id AND c.account=o.account
            LEFT JOIN payments p ON p.order_id=c.id WHERE c.id=?""", (order_id,)).fetchone()
        if not row:
            raise ValueError("Unknown order")
        return Ticket(order_id, Buyer(*row[:2]), Plan(*row[2:6]),
                      datetime.fromisoformat(row[6]), row[7], row[8] is not None, row[9])

    def summary(self, buyer):
        with self.ledger.transaction() as db:
            current = self.ledger._state(db, buyer.account)
            result = subscription_snapshot(current, utc(self.clock()))
            result["revision"] = current.revision if current else 0
            result["channel"] = buyer.channel
            result["plans"] = [vars(p).copy() for p in CATALOG[buyer.channel]]
            return result

    @staticmethod
    def _check_current(db, ticket, now):
        current = Store._revision(db, ticket.buyer.account, now)
        if ticket.paid or now >= ticket.until or current != ticket.revision:
            raise ValueError("Stale checkout")

    @staticmethod
    def _revision(db, account, now):
        row = db.execute("SELECT revision, pending, expiry FROM accounts WHERE id=?",
                         (account,)).fetchone()
        if row and row[1] and datetime.fromisoformat(row[2]) > now:
            raise ValueError("Activation in progress")
        return row[0] if row else 0

    def create(self, buyer, code, request, revision):
        if (type(revision) is not int or revision < 0 or not isinstance(request, str)
                or not re.fullmatch(r"[a-zA-Z0-9_-]{16,64}", request)):
            raise ValueError("Invalid request")
        plan = next((p for p in CATALOG[buyer.channel] if p.code == code), None)
        if not plan:
            raise ValueError("Unknown plan")
        with self.ledger.transaction() as db:
            now = utc(self.clock())
            row = db.execute("SELECT id FROM checkouts_v1 WHERE account=? AND request=?",
                             (buyer.account, request)).fetchone()
            if row:
                found = self._ticket(db, row[0])
                if (found.buyer, found.plan, found.revision) != (buyer, plan, revision):
                    raise ValueError("Conflicting retry")
                if not found.paid:
                    self._check_current(db, found, now)
                return found
            if revision != self._revision(db, buyer.account, now):
                raise ValueError("Refresh before renewing")
            # Do not open a second checkout on another tab or channel.
            if db.execute("""SELECT 1 FROM checkouts_v1 c LEFT JOIN payments p ON p.order_id=c.id
                    WHERE c.account=? AND c.revision=? AND c.until>? AND p.id IS NULL""",
                          (buyer.account, revision, now.isoformat())).fetchone():
                raise ValueError("Checkout already open")
            order_id = secrets.token_urlsafe(24)
            db.execute("INSERT INTO orders VALUES (?,?,?,?,?)",
                       (order_id, buyer.account, plan.days, plan.amount_minor, plan.currency))
            db.execute("INSERT INTO checkouts_v1 VALUES (?,?,?,?,?,?,?,NULL)",
                       (order_id, buyer.account, request, buyer.tg_id, code,
                        (now + timedelta(minutes=10)).isoformat(), revision))
            return self._ticket(db, order_id)

    def approve_stars(self, query):
        """Only for a pre_checkout_query from an authenticated bot update."""
        user = telegram_user(query["from"]["id"])
        qid = query["id"]
        if not isinstance(qid, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", qid):
            raise ValueError("Invalid query")
        with self.ledger.transaction() as db:
            ticket = self._ticket(db, query["invoice_payload"])
            self._check_current(db, ticket, utc(self.clock()))
            if (user != ticket.buyer.tg_id or query["currency"] != "XTR"
                    or type(query["total_amount"]) is not int
                    or query["total_amount"] != ticket.plan.amount_minor
                    or ticket.approval not in (None, qid)):
                raise ValueError("Unexpected Stars pre-checkout")
            write_one(db, "UPDATE checkouts_v1 SET approval=? WHERE id=?", (qid, ticket.id))
            return {"pre_checkout_query_id": qid, "ok": True}

    @staticmethod
    def _review_locked(db, ticket, charge, kind, now):
        # A provider identifier must never be reassigned to a different order,
        # including a charge first seen as a refund or a late notification.
        conflict = db.execute("""SELECT 1 FROM payments WHERE id=? AND order_id<>?
            UNION ALL SELECT 1 FROM checkout_review WHERE charge=? AND order_id<>?
            LIMIT 1""", (charge, ticket.id, charge, ticket.id)).fetchone()
        if conflict:
            raise ValueError("Conflicting payment identifier")
        db.execute("""INSERT INTO checkout_review VALUES (?,?,?,?)
            ON CONFLICT(charge,kind,order_id) DO NOTHING""",
                   (charge, kind, ticket.id, now.isoformat()))
        if not db.execute("""SELECT 1 FROM checkout_review
                          WHERE charge=? AND kind=? AND order_id=?""",
                          (charge, kind, ticket.id)).fetchone():
            raise sqlite3.IntegrityError("Review entry was not recorded")

    def _settle(self, payment, payer):
        validate_receipt(payment)
        with self.ledger.transaction() as db:
            now = utc(self.clock())
            ticket = self._ticket(db, payment.order_id)
            if (ticket.buyer.tg_id != payer or
                    (payer is not None and not ticket.approval)):
                raise ValueError("Wrong payer or channel")
            if (payment.amount_minor, payment.currency) != (ticket.plan.amount_minor, ticket.plan.currency):
                raise ValueError("Order or amount mismatch")
            # The exact payment was already credited. Its callback may be
            # redelivered after a refund, but the refund stays in review and
            # that old callback must not create a second (charge) review.
            if ticket.paid and db.execute("SELECT 1 FROM payments WHERE order_id=? AND id=?",
                                          (ticket.id, payment.provider_id)).fetchone():
                return self.ledger._apply_locked(db, payment, now)
            if db.execute("SELECT 1 FROM checkout_review WHERE charge=?",
                          (payment.provider_id,)).fetchone():
                raise ValueError("Payment held for review")
            if not ticket.paid:
                try:
                    self._check_current(db, ticket, now)
                except ValueError:
                    pass  # The verified receipt arrived after the checkout closed.
                else:
                    return self.ledger._apply_locked(db, payment, now)
            self._review_locked(db, ticket, payment.provider_id, "charge", now)
        # Commit the hold before reporting the rejection to the adapter.
        raise ValueError("Payment held for review")

    def successful_stars(self, message):
        """Trusted bot transport only. Never accept a browser's invoice status."""
        payer = telegram_user(message["from"]["id"])
        p = message["successful_payment"]
        if (p["currency"] != "XTR" or "is_recurring" in p or "subscription_expiration_date" in p
                or "is_first_recurring" in p):
            raise ValueError("Only one-time Stars payments supported")
        return self._settle(VerifiedPayment(
            receipt_id("mini", p["telegram_payment_charge_id"]), p["invoice_payload"],
            p["total_amount"], "XTR", True), payer)

    @staticmethod
    def _read_web_payment(payment_id, read_provider, merchant):
        if not isinstance(merchant, str) or not merchant.strip():
            raise ValueError("Missing merchant")
        key = receipt_id("web", payment_id)
        p = read_provider(payment_id)
        if (not isinstance(p, dict) or p.get("merchant") != merchant
                or p.get("id") != payment_id or p.get("currency") != "RUB"
                or p.get("status") != "succeeded"
                or type(p.get("amount_minor")) is not int or p["amount_minor"] <= 0):
            raise ValueError("Payment needs reconciliation")
        return key, p

    def web_receipt(self, payment_id, read_provider, merchant):
        """Re-read by provider ID. read_provider returns a normalized, trusted record."""
        key, p = self._read_web_payment(payment_id, read_provider, merchant)
        refund = p.get("refunded_amount_minor", 0)
        if p.get("refunded") is not False or type(refund) is not int or refund != 0:
            raise ValueError("Payment needs reconciliation")
        return self._settle(VerifiedPayment(
            key, p.get("order"), p["amount_minor"], "RUB", True), None)

    def review_web_refund(self, payment_id, read_provider, merchant):
        """Queue a verified full refund only; no provider write or access changes."""
        key, p = self._read_web_payment(payment_id, read_provider, merchant)
        refunded = p.get("refunded_amount_minor")
        if (p.get("refunded") is not True or type(refunded) is not int
                or refunded != p["amount_minor"]):
            raise ValueError("Full refund not confirmed")
        with self.ledger.transaction() as db:
            ticket = self._ticket(db, p.get("order"))
            if (ticket.buyer.channel != "web" or ticket.plan.currency != "RUB"
                    or ticket.plan.amount_minor != p["amount_minor"]):
                raise ValueError("Refund and order do not match")
            self._review_locked(db, ticket, key, "refund", utc(self.clock()))

    def review_queue(self, *, limit=50, after=None):
        """Read-only operator snapshot; never expose it through the storefront."""
        if (type(limit) is not int or not 1 <= limit <= 100
                or (after is not None and (type(after) is not int or after < 0))):
            raise ValueError("Invalid review page")
        with self.ledger.transaction() as db:
            rows = db.execute("""SELECT r.rowid, r.kind, r.charge, r.order_id, r.received,
                    o.amount, o.currency, p.id, a.revision, a.expiry
                FROM checkout_review r JOIN orders o ON o.id=r.order_id
                LEFT JOIN payments p ON p.order_id=o.id
                LEFT JOIN accounts a ON a.id=o.account
                WHERE r.rowid>? ORDER BY r.rowid LIMIT ?""",
                (after or 0, limit)).fetchall()
        return [
            {"sequence": seq, "kind": kind, "charge": charge, "order": order,
             "channel": "mini" if currency == "XTR" else "web",
             "received_at": received, "amount_minor": amount, "currency": currency,
             "credit": ("applied" if paid == charge else
                        "other_charge_applied" if paid is not None else "not_applied"),
             "account_revision": revision, "account_expires_at": expiry}
            for seq, kind, charge, order, received, amount, currency, paid, revision, expiry in rows
        ]


def receipt_id(channel, value):
    if not isinstance(value, str) or not value.strip() or len(value) > 512:
        raise ValueError("Missing charge")
    return channel + ":" + value


def stars_invoice(ticket):
    """Parameters for createInvoiceLink. A fixed term has no subscription_period."""
    if ticket.buyer.channel != "mini" or ticket.paid or ticket.plan.currency != "XTR":
        raise ValueError("No Stars invoice")
    title = f"TT VPN · {ticket.plan.days} дней"
    return {"title": title, "description": "Разовая оплата без автоматического продления",
            "payload": ticket.id, "currency": "XTR", "provider_token": "",
            "prices": [{"label": title, "amount": ticket.plan.amount_minor}]}
