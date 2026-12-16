"""Stripe integration tests. Stripe's API is replaced by httpx.MockTransport (no network, no keys);
webhook signatures are computed exactly as Stripe does."""
import hashlib
import hmac
import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from jobpilot.agents.application import ManualConnector
from jobpilot.config import Settings
from jobpilot.main import create_app
from jobpilot.services.billing import Billing

from .conftest import PROFILE, signup

SECRET = "whsec_test"
calls: list[httpx.Request] = []


cancel_status = [200]


def stripe_mock(request: httpx.Request) -> httpx.Response:
    calls.append(request)
    assert request.headers["authorization"] == "Bearer sk_test_x"
    if request.method == "DELETE" and "/subscriptions/" in request.url.path:
        return httpx.Response(cancel_status[0], json={})
    if request.url.path.endswith("/customers"):
        return httpx.Response(200, json={"id": "cus_1"})
    if request.url.path.endswith("/checkout/sessions"):
        return httpx.Response(200, json={"id": "cs_1", "url": "https://checkout.stripe.test/c/cs_1"})
    if request.url.path.endswith("/billing_portal/sessions"):
        return httpx.Response(200, json={"url": "https://billing.stripe.test/p/1"})
    return httpx.Response(404, json={"error": {"message": "nope"}})


@pytest.fixture
def bclient():
    calls.clear()
    st = Settings(database_url="sqlite:///:memory:", secret_key="t", stripe_secret_key="sk_test_x", stripe_webhook_secret=SECRET,
                  stripe_prices={"starter": "price_s", "professional": "price_p", "premium": "price_x"})
    app = create_app(st, connectors={"manual": ManualConnector()}, billing=Billing(st, httpx.Client(transport=httpx.MockTransport(stripe_mock))))
    with TestClient(app) as c:
        yield c


def signed(payload: dict, secret=SECRET, ts=None):
    body = json.dumps(payload).encode()
    ts = int(ts or time.time())
    sig = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return body, {"Stripe-Signature": f"t={ts},v1={sig}", "Content-Type": "application/json"}


def uid_of(client, h):
    return client.get("/api/me", headers=h).json()


def test_plans_have_new_names_and_feature_limits(client, user):
    me = client.get("/api/me", headers=user).json()
    assert me["plan"] == "free"
    lim = me["usage"]["limits"]
    for k in ("ats_checks", "mock_interviews", "career_agent_runs", "exports", "linkedin_tools", "daily_applications"):
        assert k in lim and k in me["usage"]["used"]
    b = client.get("/api/billing", headers=user).json()
    assert set(b["plans"]) == {"free", "starter", "professional", "premium"}
    assert b["configured"] is False and b["invoices"] == []


def test_unconfigured_billing_answers_503_not_a_crash(client, user):
    assert client.post("/api/billing/checkout", json={"plan": "starter"}, headers=user).status_code in (400, 503)
    assert client.post("/api/billing/portal", headers=user).status_code in (400, 503)
    assert client.post("/api/billing/webhook", content=b"{}").status_code == 503


def test_checkout_creates_customer_and_session_with_user_metadata(bclient):
    h = signup(bclient)
    r = bclient.post("/api/billing/checkout", json={"plan": "professional"}, headers=h)
    assert r.status_code == 200 and r.json()["url"].startswith("https://checkout.stripe.test/")
    form = dict(httpx.QueryParams(calls[-1].content.decode()))
    assert form["mode"] == "subscription" and form["line_items[0][price]"] == "price_p"
    assert form["metadata[plan]"] == "professional" and form["customer"] == "cus_1" and form["client_reference_id"]
    assert "card" not in calls[-1].content.decode().lower()           # we never handle card data
    bclient.post("/api/billing/checkout", json={"plan": "starter"}, headers=h)
    assert sum(1 for c in calls if c.url.path.endswith("/customers")) == 1          # customer reused


def test_checkout_rejects_unknown_free_or_unpriced_plan(bclient):
    h = signup(bclient)
    for plan in ("free", "gold", "accelerator"):
        assert bclient.post("/api/billing/checkout", json={"plan": plan}, headers=h).status_code == 400


def test_webhook_signature_is_enforced(bclient):
    h = signup(bclient)
    body, hdr = signed({"id": "evt_1", "type": "checkout.session.completed", "data": {"object": {}}})
    assert bclient.post("/api/billing/webhook", content=body).status_code == 400                      # no signature
    bad = {**hdr, "Stripe-Signature": hdr["Stripe-Signature"][:-4] + "0000"}
    assert bclient.post("/api/billing/webhook", content=body, headers=bad).status_code == 400          # forged
    body2, hdr2 = signed({"id": "evt_1"}, secret="other")
    assert bclient.post("/api/billing/webhook", content=body2, headers=hdr2).status_code == 400        # wrong secret
    old_body, old_hdr = signed({"id": "evt_1", "type": "x", "data": {"object": {}}}, ts=time.time() - 3600)
    assert bclient.post("/api/billing/webhook", content=old_body, headers=old_hdr).status_code == 400  # replay window
    assert bclient.get("/api/me", headers=h).json()["plan"] == "free"


def _checkout_done(client, h, plan="professional", eid="evt_c1"):
    me = client.get("/api/me", headers=h).json()
    uid = client.app_ref.state.session_factory().execute(__import__("sqlalchemy").text("select id from users where email=:e"), {"e": me["email"]}).scalar()
    body, hdr = signed({"id": eid, "type": "checkout.session.completed", "data": {"object": {
        "customer": "cus_1", "subscription": "sub_1", "client_reference_id": str(uid), "metadata": {"user_id": str(uid), "plan": plan}}}})
    return client.post("/api/billing/webhook", content=body, headers=hdr), uid


def test_completed_checkout_upgrades_plan_and_raises_limits(bclient):
    bclient.app_ref = bclient.app
    h = signup(bclient)
    r, uid = _checkout_done(bclient, h)
    assert r.status_code == 200 and r.json()["result"] == "checkout_completed"
    me = bclient.get("/api/me", headers=h).json()
    assert me["plan"] == "professional" and me["usage"]["limits"]["applications_prepared"] == 120
    b = bclient.get("/api/billing", headers=h).json()
    assert b["status"] == "active"
    acts = [a["action"] for a in bclient.get("/api/audit", headers=h).json()]
    assert "subscription_started" in acts


def test_webhook_is_idempotent(bclient):
    bclient.app_ref = bclient.app
    h = signup(bclient)
    assert _checkout_done(bclient, h)[1]
    again, _ = _checkout_done(bclient, h)
    assert again.json()["result"] == "duplicate"
    acts = [a["action"] for a in bclient.get("/api/audit", headers=h).json()]
    assert acts.count("subscription_started") == 1


def test_subscription_lifecycle_and_invoices(bclient):
    bclient.app_ref = bclient.app
    h = signup(bclient)
    _, uid = _checkout_done(bclient, h, plan="starter")
    ev = lambda i, t, o: signed({"id": i, "type": t, "data": {"object": o}})
    sub = {"id": "sub_1", "customer": "cus_1", "status": "active", "cancel_at_period_end": True, "current_period_end": 1900000000,
           "metadata": {"user_id": str(uid)}, "items": {"data": [{"price": {"id": "price_x"}}]}}
    b, hd = ev("evt_u", "customer.subscription.updated", sub)
    assert bclient.post("/api/billing/webhook", content=b, headers=hd).status_code == 200
    bill = bclient.get("/api/billing", headers=h).json()
    assert bill["plan"] == "premium" and bill["cancel_at_period_end"] is True and bill["current_period_end"].startswith("2030")
    inv = {"id": "in_1", "customer": "cus_1", "number": "A-001", "amount_paid": 5900, "currency": "usd",
           "hosted_invoice_url": "https://pay.stripe.test/i/1", "metadata": {"user_id": str(uid)}}
    b, hd = ev("evt_i", "invoice.paid", inv)
    bclient.post("/api/billing/webhook", content=b, headers=hd)
    rows = bclient.get("/api/billing", headers=h).json()["invoices"]
    assert rows[0]["amount"] == 59.0 and rows[0]["status"] == "paid" and rows[0]["number"] == "A-001"
    b, hd = ev("evt_f", "invoice.payment_failed", {**inv, "id": "in_2", "amount_paid": 0, "amount_due": 5900})
    bclient.post("/api/billing/webhook", content=b, headers=hd)
    assert bclient.get("/api/billing", headers=h).json()["status"] == "past_due"
    b, hd = ev("evt_d", "customer.subscription.deleted", {**sub, "status": "canceled"})
    bclient.post("/api/billing/webhook", content=b, headers=hd)
    assert bclient.get("/api/me", headers=h).json()["plan"] == "free"


def test_billing_data_is_per_user(bclient):
    bclient.app_ref = bclient.app
    a, b2 = signup(bclient, "a@x.com"), signup(bclient, "b@x.com")
    _checkout_done(bclient, a)
    assert bclient.get("/api/me", headers=b2).json()["plan"] == "free"
    assert bclient.get("/api/billing", headers=b2).json()["status"] == "none"


def test_legacy_plan_names_are_migrated_and_still_enforced():
    from sqlalchemy import text
    app = create_app(Settings(database_url="sqlite:///:memory:", secret_key="t"), connectors={"manual": ManualConnector()})
    with TestClient(app) as c:
        h = signup(c)
        with app.state.engine.begin() as conn:
            conn.execute(text("update users set plan='accelerator'"))
        # a row written under the old name still resolves to the new plan limits
        assert c.get("/api/me", headers=h).json()["plan"] == "professional"
        from jobpilot.main import _migrate_legacy_plans
        _migrate_legacy_plans(app.state.engine)
        with app.state.engine.begin() as conn:
            assert conn.execute(text("select plan from users")).scalar() == "professional"


def test_daily_application_limit_is_enforced(client, user):
    auth = user
    from .test_workflow import search
    search(client, auth)
    jobs = client.get("/api/jobs", headers=auth).json()
    assert len(jobs) >= 4
    r = client.put("/api/application-preferences", json={"daily_limit": 1}, headers=auth)
    assert r.status_code == 200 and r.json()["daily_limit"] == 1
    assert client.post(f"/api/jobs/{jobs[0]['id']}/prepare", headers=auth).status_code == 201
    r2 = client.post(f"/api/jobs/{jobs[1]['id']}/prepare", headers=auth)
    assert r2.status_code == 402 and "Daily application limit" in r2.json()["detail"]


def test_subscriber_cannot_check_out_twice(bclient):
    bclient.app_ref = bclient.app
    h = signup(bclient)
    _checkout_done(bclient, h, plan="starter")
    r = bclient.post("/api/billing/checkout", json={"plan": "premium"}, headers=h)
    assert r.status_code == 400 and "Manage billing" in r.json()["detail"]
    assert not any(c.url.path.endswith("/checkout/sessions") for c in calls)
    assert bclient.post("/api/billing/portal", headers=h).status_code == 200


def test_account_deletion_cancels_the_subscription_first(bclient):
    bclient.app_ref = bclient.app
    h = signup(bclient)
    _checkout_done(bclient, h)
    bclient.post("/api/interviews/events", json={"starts_at": "2030-01-01T10:00"}, headers=h)
    cancel_status[0] = 500                                     # Stripe down: keep the account, don't keep charging a ghost
    assert bclient.delete("/api/account", headers=h).status_code == 502
    assert bclient.get("/api/me", headers=h).status_code == 200
    cancel_status[0] = 200
    assert bclient.delete("/api/account", headers=h).status_code == 204
    assert [c.url.path for c in calls if c.method == "DELETE"][-1].endswith("/subscriptions/sub_1")
    assert bclient.get("/api/me", headers=h).status_code == 401
