from __future__ import annotations

from fastapi import HTTPException, Request

from ..config import Settings
from ..db import ROLE_ADMIN, Database


def db(request: Request) -> Database:
    return request.app.state.db


def settings(request: Request) -> Settings:
    return request.app.state.settings


def actor(request: Request) -> str:
    # Until authentication exists (M6) the server only listens on localhost.
    return getattr(request.state, "user", None) or "local"


def role(request: Request) -> str:
    """With login off (localhost only) the local user is an admin."""
    if not settings(request).auth:
        return ROLE_ADMIN
    return getattr(request.state, "role", None) or "operator"


def require_admin(request: Request) -> None:
    if role(request) != ROLE_ADMIN:
        raise HTTPException(status_code=403, detail="only admins can manage users")
