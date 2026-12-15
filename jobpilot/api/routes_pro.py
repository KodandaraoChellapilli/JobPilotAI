"""Career-platform endpoints: billing, resume studio, interviews, career agent, market intelligence.
Kept separate from routes.py (core job-search flow) so each file stays readable."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select

from .. import models as M
from ..agents.base import AgentContext
from ..services import billing as billing_svc
from ..services import ledger
from . import schemas as S
from .deps import get_ctx, get_db

pro = APIRouter(prefix="/api")


def _billing(request: Request) -> billing_svc.Billing:
    return request.app.state.billing


def _billing_call(fn, *a):
    try:
        return fn(*a)
    except billing_svc.NotConfigured as exc:
        raise HTTPException(503, str(exc)) from None
    except billing_svc.BillingError as exc:
        raise HTTPException(400, str(exc)) from None


# ------------------------------------------------------------------ billing
@pro.get("/billing")
def billing_status(request: Request, ctx: AgentContext = Depends(get_ctx)):
    return {**_billing(request).summary(ctx.db, ctx.user), "usage": ledger.usage_summary(ctx.db, ctx.user)}


@pro.post("/billing/checkout")
def billing_checkout(body: S.CheckoutIn, request: Request, ctx: AgentContext = Depends(get_ctx)):
    url = _billing_call(_billing(request).checkout, ctx.db, ctx.user, body.plan)
    ctx.db.commit()                       # keep the Stripe customer id we just created even if the user abandons checkout
    return {"url": url}


@pro.post("/billing/portal")
def billing_portal(request: Request, ctx: AgentContext = Depends(get_ctx)):
    return {"url": _billing_call(_billing(request).portal, ctx.db, ctx.user)}


@pro.post("/billing/webhook")
async def billing_webhook(request: Request, db=Depends(get_db)):
    """Called by Stripe. Authenticated by signature only; unsigned or stale requests are rejected."""
    b = _billing(request)
    payload = await request.body()
    event = _billing_call(b.verify, payload, request.headers.get("stripe-signature", ""))
    return {"received": True, "result": b.handle_event(db, event)}


# ------------------------------------------------------------------ application preferences
@pro.get("/application-preferences")
def get_application_preferences(ctx: AgentContext = Depends(get_ctx)):
    from ..services.prefs import get_prefs
    return get_prefs(ctx.db, ctx.user.id)


@pro.put("/application-preferences")
def put_application_preferences(body: S.ApplyPrefsIn, ctx: AgentContext = Depends(get_ctx)):
    from ..services.prefs import set_prefs
    prefs = set_prefs(ctx.db, ctx.user.id, **body.model_dump(exclude_none=True))
    ledger.audit(ctx.db, ctx.user.id, "preferences_updated", **prefs)
    return prefs
