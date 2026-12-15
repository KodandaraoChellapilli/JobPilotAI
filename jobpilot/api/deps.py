from __future__ import annotations

from fastapi import Depends, Header, HTTPException, Request

from ..agents.base import AgentContext
from ..models import User
from ..services.security import read_token


def get_db(request: Request):
    db = request.app.state.session_factory()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def current_user(request: Request, authorization: str = Header(default=""), db=Depends(get_db)) -> User:
    token = authorization.removeprefix("Bearer ").strip()
    uid = read_token(token, request.app.state.settings.secret_key) if token else None
    user = db.get(User, uid) if uid else None
    if user is None:
        raise HTTPException(401, "Not signed in, or your session expired.")
    return user


def get_ctx(request: Request, db=Depends(get_db), user: User = Depends(current_user)) -> AgentContext:
    s = request.app.state
    return AgentContext(db=db, user=user, llm=s.llm, settings=s.settings, sources=s.sources)
