"""Shared agent context: DB session, user, LLM (with usage metering) and audit helpers."""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from ..config import Settings
from ..llm import LLMError, LLMProvider, LLMResult
from ..models import Profile, UsageRecord, User
from ..services import ledger


class AgentError(Exception):
    """A user-facing problem (bad input, missing prerequisite). Mapped to HTTP 4xx."""


@dataclass
class AgentContext:
    db: Session
    user: User
    llm: LLMProvider
    settings: Settings
    sources: list

    def profile(self) -> Profile:
        p = self.db.query(Profile).filter_by(user_id=self.user.id).one_or_none()
        if p is None:
            raise AgentError("Create your candidate profile first.")
        return p

    def profile_dict(self) -> dict:
        p = self.profile()
        return {c.name: getattr(p, c.name) for c in Profile.__table__.columns}

    def generate(self, agent: str, task: str, facts: dict, instructions: str = "") -> LLMResult | None:
        """Metered LLM call. Returns None on provider failure so callers can degrade gracefully."""
        ledger.check_limit(self.db, self.user, "llm_calls")
        try:
            res = self.llm.generate(task, facts, instructions)
        except (LLMError, NotImplementedError) as exc:
            ledger.audit(self.db, self.user.id, "llm_failed", actor=f"agent:{agent}", task=task, error=str(exc))
            return None
        self.db.add(UsageRecord(user_id=self.user.id, agent=agent, task=task, model=res.model, tokens_in=res.tokens_in, tokens_out=res.tokens_out))
        return res

    def audit(self, agent: str, action: str, **detail) -> None:
        ledger.audit(self.db, self.user.id, action, actor=f"agent:{agent}", **detail)
