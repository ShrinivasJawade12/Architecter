"""Authentication API: register, login, logout, and 'who am I'.

All four endpoints are thin wrappers over helpers in `utils.py`, which store
users in SQLite and hand out bearer tokens. Clients send the token back as an
`Authorization: Bearer <token>` header on every protected request.
"""
from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel
from . import utils

router = APIRouter(prefix="/api/auth", tags=["auth"])


class AuthReq(BaseModel):
    """Request body for register/login — a username and password."""
    username: str
    password: str


@router.post("/register")
def register(body: AuthReq):
    """Create a new account and return a fresh login token.

    Returns 400 if the username is taken or the input is invalid."""
    try:
        token, username = utils.register_user(body.username, body.password)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"token": token, "username": username}


@router.post("/login")
def login(body: AuthReq):
    """Verify credentials and return a login token. Returns 401 on bad creds."""
    try:
        token, username = utils.login_user(body.username, body.password)
    except ValueError as e:
        raise HTTPException(401, str(e))
    return {"token": token, "username": username}


@router.post("/logout")
def logout(authorization: str | None = Header(None)):
    """Invalidate the caller's current bearer token."""
    utils.logout_user(utils._token(authorization))
    return {"ok": True}


@router.get("/me")
def me(authorization: str | None = Header(None)):
    """Return the current user for a valid token, or 401 if not signed in."""
    return utils._require_user(authorization)
