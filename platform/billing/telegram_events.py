"""Private Bot API adapter. Consumes synthetic webhook envelopes, never sends data.
Return values describe a reply for a future transport or a local disposition.
"""
import hmac
import json
import re
import sqlite3

from mini_auth import unique_object
from sqlite_ledger import utc
from storefront import receipt_id, telegram_user


class BotEvents:
    def __init__(self, store, webhook_secret):
        if not isinstance(webhook_secret, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{32,128}", webhook_secret):
            raise ValueError("A separate delivery secret is required")
        self.store, self._secret = store, webhook_secret

    def handle(self, header, raw):
        if (not isinstance(header, str) or not header.isascii()
                or not hmac.compare_digest(self._secret, header)):
            raise PermissionError("Untrusted update")
        if not isinstance(raw, bytes) or len(raw) > 65536:
            raise ValueError("Invalid envelope")
        update = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
        if not isinstance(update, dict) or type(update.get("update_id")) is not int:
            raise ValueError("Invalid update")
        if "pre_checkout_query" in update:
            query = update["pre_checkout_query"]
            if not isinstance(query, dict) or not isinstance(query.get("id"), str):
                raise ValueError("Invalid query")
            try:
                reply = self.store.approve_stars(query)
            except (TypeError, KeyError, ValueError, sqlite3.IntegrityError):
                reply = {"pre_checkout_query_id": query["id"], "ok": False,
                         "error_message": "Заказ недоступен. Проверьте статус подписки."}
            return {"method": "answerPreCheckoutQuery", **reply}

        message = update.get("message", {})
        if message.get("chat", {}).get("type") != "private":
            return {"state": "ignored"}
        sender = telegram_user(message["from"]["id"])
        if message["chat"]["id"] != sender:
            raise ValueError("Unexpected chat")
        if "refunded_payment" in message:
            self._review(sender, message["refunded_payment"], "refund")
            return {"state": "review"}
        if "successful_payment" in message:
            try:
                self.store.successful_stars(message)
            except ValueError:
                self._review(sender, message["successful_payment"], "charge")
                return {"state": "review"}
            return {"state": "recorded"}
        if message.get("text") == "/paysupport":
            return {"method": "sendMessage", "chat_id": sender, "text":
                    "Демо TT VPN. Если заказ уже принят, проверьте статус подписки. "
                    "Не повторяйте оплату и не передавайте пароли или ссылки. "
                    "Реальные обращения и возвраты на стенде отключены."}
        if message.get("text") == "/start":
            return {"method": "sendMessage", "chat_id": sender,
                    "text": "TT VPN · Демо подписок. Платежи отключены. Помощь — /paysupport.",
                    "reply_markup": {"inline_keyboard": [[{"text": "Моя подписка",
                    "web_app": {"url": "https://store.invalid/mini"}}]]}}
        return {"state": "ignored"}

    def _review(self, sender, payment, kind):
        # A reversal may arrive first. Preserve a minimal tombstone even then.
        charge = receipt_id("mini", payment["telegram_payment_charge_id"])
        with self.store.ledger.transaction() as db:
            ticket = self.store._ticket(db, payment["invoice_payload"])
            if (ticket.buyer.tg_id != sender or payment["currency"] != "XTR"
                    or type(payment["total_amount"]) is not int
                    or payment["total_amount"] != ticket.plan.amount_minor):
                raise ValueError("Invalid review event")
            db.execute("INSERT OR IGNORE INTO checkout_review VALUES (?,?,?,?)",
                       (charge, kind, ticket.id, utc(self.store.clock()).isoformat()))
