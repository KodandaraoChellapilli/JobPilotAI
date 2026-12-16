"""Stripe billing over the plain REST API (no SDK): Checkout, Billing Portal and signed webhooks.

Stripe is the source of truth. We never see card data (Checkout is hosted by Stripe); webhooks - verified
with the signing secret and applied idempotently - update the local mirror and the user's plan."""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import datetime, timezone
from urllib.parse import urlencode

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import LEGACY_PLANS, PLANS, Settings
from ..models import Invoice, StripeEvent, Subscription, User
from . import ledger

API = "https://api.stripe.com/v1"
ACTIVE = {"active", "trialing"}
ONGOING = ACTIVE | {"past_due", "unpaid", "incomplete", "paused"}     # Stripe may still charge these


class BillingError(Exception):
    pass


class NotConfigured(BillingError):
    pass


def _flatten(d: dict, prefix: str = "") -> list[tuple[str, str]]:
    out = []
    for k, v in d.items():
        key = f"{prefix}[{k}]" if prefix else k
        if isinstance(v, dict):
            out += _flatten(v, key)
        elif isinstance(v, list):
            for i, x in enumerate(v):
                out += _flatten(x, f"{key}[{i}]") if isinstance(x, dict) else [(f"{key}[{i}]", str(x))]
        else:
            out.append((key, str(v)))
    return out


class Billing:
    def __init__(self, settings: Settings, http: httpx.Client | None = None):
        self.s = settings
        self.http = http or httpx.Client(timeout=20)

    @property
    def configured(self) -> bool:
        return bool(self.s.stripe_secret_key and self.s.stripe_prices)

    def _post(self, path: str, data: dict) -> dict:
        if not self.s.stripe_secret_key:
            raise NotConfigured("Billing is not configured on this server (STRIPE_SECRET_KEY missing).")
        try:
            r = self.http.post(f"{API}{path}", content=urlencode(_flatten(data)),
                               headers={"Authorization": f"Bearer {self.s.stripe_secret_key}",
                                        "Content-Type": "application/x-www-form-urlencoded"})
        except httpx.HTTPError as exc:
            raise BillingError(f"Could not reach Stripe: {exc}") from exc
        if r.status_code >= 400:
            try:
                msg = r.json()["error"]["message"]
            except Exception:
                msg = r.text[:200]
            raise BillingError(f"Stripe error: {msg}")
        return r.json()

    # ---- user-facing actions
    def sub_row(self, db: Session, user: User) -> Subscription:
        sub = db.scalar(select(Subscription).where(Subscription.user_id == user.id))
        if sub is None:
            sub = Subscription(user_id=user.id, plan=ledger.plan_of(user))
            db.add(sub)
            db.flush()
        return sub

    def checkout(self, db: Session, user: User, plan: str) -> str:
        price = self.s.stripe_prices.get(plan)
        if plan not in PLANS or plan == "free" or not price:
            raise BillingError(f"'{plan}' is not available for purchase.")
        sub = self.sub_row(db, user)
        if sub.stripe_subscription_id and sub.status in ONGOING:        # a second Checkout would bill them twice
            raise BillingError("You already have a subscription. Use 'Manage billing' to change or cancel your plan.")
        if not sub.stripe_customer_id:
            sub.stripe_customer_id = self._post("/customers", {"email": user.email, "metadata": {"user_id": user.id}})["id"]
            db.flush()
        sess = self._post("/checkout/sessions", {
            "mode": "subscription", "customer": sub.stripe_customer_id, "client_reference_id": user.id,
            "line_items": [{"price": price, "quantity": 1}],
            "success_url": f"{self.s.public_url}/?billing=success", "cancel_url": f"{self.s.public_url}/?billing=cancelled",
            "metadata": {"user_id": user.id, "plan": plan}, "subscription_data": {"metadata": {"user_id": user.id, "plan": plan}},
        })
        ledger.audit(db, user.id, "checkout_started", plan=plan)
        return sess["url"]

    def portal(self, db: Session, user: User) -> str:
        sub = self.sub_row(db, user)
        if not sub.stripe_customer_id:
            raise BillingError("You have no billing account yet. Choose a plan first.")
        return self._post("/billing_portal/sessions", {"customer": sub.stripe_customer_id, "return_url": f"{self.s.public_url}/"})["url"]

    def cancel_for_deletion(self, db: Session, user: User) -> None:
        """Stop charges before an account is erased. Raises (so deletion is aborted) if Stripe can't confirm."""
        sub = db.scalar(select(Subscription).where(Subscription.user_id == user.id))
        if not sub or not sub.stripe_subscription_id or sub.status not in ONGOING:
            return
        if not self.s.stripe_secret_key:
            raise NotConfigured("You have an active subscription and billing is unavailable, so the account was not deleted.")
        try:
            r = self.http.delete(f"{API}/subscriptions/{sub.stripe_subscription_id}", headers={"Authorization": f"Bearer {self.s.stripe_secret_key}"})
        except httpx.HTTPError as exc:
            raise BillingError(f"Could not reach Stripe to cancel your subscription, so the account was not deleted: {exc}") from exc
        if r.status_code >= 400 and r.status_code != 404:               # 404: already gone at Stripe
            raise BillingError("Stripe could not cancel your subscription, so the account was not deleted. Please try again.")

    # ---- webhooks
    def verify(self, payload: bytes, header: str, tolerance: int = 300, now: float | None = None) -> dict:
        secret = self.s.stripe_webhook_secret
        if not secret:
            raise NotConfigured("STRIPE_WEBHOOK_SECRET is not set.")
        try:
            parts = dict(p.split("=", 1) for p in header.split(",") if "=" in p)
            ts = int(parts["t"])
        except (KeyError, ValueError):
            raise BillingError("Malformed Stripe-Signature header.") from None
        sigs = [p.split("=", 1)[1] for p in header.split(",") if p.startswith("v1=")]
        expected = hmac.new(secret.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
        if not any(hmac.compare_digest(expected, s) for s in sigs):
            raise BillingError("Signature verification failed.")
        if abs((now if now is not None else time.time()) - ts) > tolerance:
            raise BillingError("Webhook timestamp outside tolerance (possible replay).")
        return json.loads(payload)

    def _user_for(self, db: Session, obj: dict) -> User | None:
        meta = obj.get("metadata") or {}
        uid = meta.get("user_id") or obj.get("client_reference_id")
        if uid and str(uid).isdigit():
            return db.get(User, int(uid))
        sub = db.scalar(select(Subscription).where(Subscription.stripe_customer_id == obj.get("customer", "-")))
        return db.get(User, sub.user_id) if sub else None

    def _plan_from_price(self, obj: dict) -> str | None:
        ids = {i.get("price", {}).get("id") for i in (obj.get("items") or {}).get("data", [])}
        for plan, price in self.s.stripe_prices.items():
            if price in ids:
                return plan
        return (obj.get("metadata") or {}).get("plan")

    def handle_event(self, db: Session, event: dict) -> str:
        """Apply one verified event. Returns what happened (for logs/tests)."""
        eid, typ, obj = event.get("id", ""), event.get("type", ""), (event.get("data") or {}).get("object", {})
        if eid and db.scalar(select(StripeEvent).where(StripeEvent.event_id == eid)):
            return "duplicate"
        user = self._user_for(db, obj)
        result = "ignored"
        if user is not None:
            sub = self.sub_row(db, user)
            if typ == "checkout.session.completed":
                sub.stripe_customer_id = obj.get("customer") or sub.stripe_customer_id
                sub.stripe_subscription_id = obj.get("subscription") or sub.stripe_subscription_id
                plan = (obj.get("metadata") or {}).get("plan")
                if plan in PLANS:
                    sub.plan, sub.status, user.plan = plan, "active", plan
                    ledger.audit(db, user.id, "subscription_started", actor="system", plan=plan)
                    ledger.notify(db, user.id, "billing", f"Welcome to {plan.title()}! Your new limits are active.")
                result = "checkout_completed"
            elif typ in ("customer.subscription.created", "customer.subscription.updated", "customer.subscription.deleted"):
                status = "canceled" if typ.endswith("deleted") else obj.get("status", "")
                plan = self._plan_from_price(obj)
                sub.stripe_subscription_id, sub.status = obj.get("id", sub.stripe_subscription_id), status
                sub.cancel_at_period_end = bool(obj.get("cancel_at_period_end"))
                if obj.get("current_period_end"):
                    sub.current_period_end = datetime.fromtimestamp(int(obj["current_period_end"]), timezone.utc).date().isoformat()
                if status in ACTIVE and plan in PLANS:
                    sub.plan = user.plan = plan
                elif status in ("canceled", "unpaid", "incomplete_expired"):
                    sub.plan = user.plan = "free"
                    ledger.audit(db, user.id, "subscription_ended", actor="system", status=status)
                    ledger.notify(db, user.id, "billing", "Your subscription ended; you're back on the Free plan.")
                result = f"subscription_{status}"
            elif typ in ("invoice.paid", "invoice.payment_failed"):
                inv = db.scalar(select(Invoice).where(Invoice.stripe_invoice_id == obj.get("id", "")))
                if inv is None:
                    inv = Invoice(user_id=user.id, stripe_invoice_id=obj.get("id", ""))
                    db.add(inv)
                inv.number, inv.amount_cents = obj.get("number") or "", int(obj.get("amount_paid") or obj.get("amount_due") or 0)
                inv.currency, inv.hosted_url = obj.get("currency", "usd"), obj.get("hosted_invoice_url") or ""
                inv.status = "paid" if typ == "invoice.paid" else "payment_failed"
                if typ == "invoice.payment_failed":
                    sub.status = "past_due"
                    ledger.notify(db, user.id, "billing", "Your last payment failed. Update your card in Billing to keep your plan.")
                result = typ.split(".", 1)[1]
        if eid:
            db.add(StripeEvent(event_id=eid))
        return result

    def summary(self, db: Session, user: User) -> dict:
        sub = self.sub_row(db, user)
        invoices = db.scalars(select(Invoice).where(Invoice.user_id == user.id).order_by(Invoice.id.desc()).limit(24)).all()
        return {
            "configured": self.configured, "plan": ledger.plan_of(user), "status": sub.status, "cancel_at_period_end": sub.cancel_at_period_end,
            "current_period_end": sub.current_period_end, "purchasable": sorted(self.s.stripe_prices),
            "plans": {p: lim for p, lim in PLANS.items()},
            "invoices": [{"number": i.number, "amount": round(i.amount_cents / 100, 2), "currency": i.currency.upper(), "status": i.status,
                          "url": i.hosted_url, "date": i.created_at.date().isoformat()} for i in invoices],
        }
