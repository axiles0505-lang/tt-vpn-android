"""Private checkout domain. No provider clients or externally accessible callbacks."""
from dataclasses import dataclass
from datetime import datetime, timedelta
import re
import secrets

from renewal import Plan, VerifiedPayment, validate_receipt
from sqlite_ledger import utc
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
            db.execute("UPDATE checkouts_v1 SET approval=? WHERE id=?", (qid, ticket.id))
            return {"pre_checkout_query_id": qid, "ok": True}

    def _settle(self, payment, payer):
        validate_receipt(payment)
        with self.ledger.transaction() as db:
            now = utc(self.clock())
            ticket = self._ticket(db, payment.order_id)
            if (ticket.buyer.tg_id != payer or
                    (payer is not None and not ticket.approval)):
                raise ValueError("Wrong payer or channel")
            if db.execute("SELECT 1 FROM checkout_review WHERE charge=? AND kind='refund'",
                          (payment.provider_id,)).fetchone():
                raise ValueError("Charge previously refunded")
            if not ticket.paid:
                # Quarantine late/conflicting receipts for reconciliation upstream.
                self._check_current(db, ticket, now)
            return self.ledger._apply_locked(db, payment, now)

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

    def web_receipt(self, payment_id, read_provider, merchant):
        """Re-read by provider ID. read_provider returns a normalized, trusted record."""
        key = receipt_id("web", payment_id)
        p = read_provider(payment_id)
        if (not isinstance(merchant, str) or not merchant.strip() or p["merchant"] != merchant
                or p["id"] != payment_id or p["currency"] != "RUB" or p["status"] != "succeeded"
                or p["refunded"] is not False):
            raise ValueError("Payment needs reconciliation")
        return self._settle(VerifiedPayment(
            key, p["order"], p["amount_minor"], "RUB", True), None)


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
