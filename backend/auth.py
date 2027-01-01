"""Google sign-in restricted to an allowlist, kept in a signed HttpOnly cookie."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from google.auth.exceptions import GoogleAuthError, TransportError
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2 import id_token
from itsdangerous import BadSignature, URLSafeTimedSerializer
from pydantic import BaseModel

import config

COOKIE = "remindme_session"
MAX_AGE = 30 * 24 * 60 * 60
serializer = URLSafeTimedSerializer(config.SESSION_SECRET, salt="session")
router = APIRouter(prefix="/api")


class User(BaseModel):
    email: str
    name: str
    picture: str | None = None


class GoogleCredential(BaseModel):
    credential: str


def current_user(request: Request) -> User:
    try:
        user = User(**serializer.loads(request.cookies.get(COOKIE, ""), max_age=MAX_AGE))
    except BadSignature:
        raise HTTPException(401, "Silakan masuk dulu.") from None
    # Checked on every request so removing an email revokes its existing sessions.
    if user.email not in config.ALLOWED_EMAILS:
        raise HTTPException(401, "Akun ini tidak lagi punya akses.")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


@router.get("/config")
def public_config() -> dict[str, str]:
    return {"google_client_id": config.GOOGLE_CLIENT_ID}


@router.post("/auth/google")
def sign_in(body: GoogleCredential, response: Response) -> User:
    try:
        claims = id_token.verify_oauth2_token(
            body.credential, GoogleRequest(), config.GOOGLE_CLIENT_ID, clock_skew_in_seconds=10
        )
    except TransportError:
        raise HTTPException(503, "Google sedang tidak bisa dihubungi. Coba lagi.") from None
    except (ValueError, GoogleAuthError):
        raise HTTPException(401, "Login Google tidak valid. Coba lagi.") from None

    email = str(claims.get("email", "")).lower()
    if claims.get("email_verified") is not True or email not in config.ALLOWED_EMAILS:
        raise HTTPException(403, "Akun Google ini tidak terdaftar untuk aplikasi ini.")

    user = User(email=email, name=claims.get("name") or email, picture=claims.get("picture"))
    response.set_cookie(
        COOKIE,
        serializer.dumps(user.model_dump()),
        max_age=MAX_AGE,
        httponly=True,
        secure=config.ON_VERCEL,
        samesite="lax",
    )
    return user


@router.get("/auth/me")
def me(user: CurrentUser) -> User:
    return user


@router.post("/auth/logout", status_code=204)
def sign_out(response: Response) -> None:
    response.delete_cookie(COOKIE)
