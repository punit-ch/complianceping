from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies import SESSION_COOKIE, CurrentUser
from app.core.config import Settings, get_settings
from app.core.security import derive_csrf_token
from app.db.session import get_db
from app.models import Firm, User
from app.schemas.auth import FirmOut, LoginRequest, SessionInfo, UserOut
from app.services import auth as auth_service
from app.services.auth import InvalidCredentials, RateLimited

router = APIRouter(prefix="/auth", tags=["auth"])


def _client_ip(request: Request) -> str:
    # Behind a proxy, run uvicorn with --proxy-headers so this is the real client address.
    return request.client.host if request.client else "unknown"


def _session_info(user: User, firm: Firm, csrf_token: str) -> SessionInfo:
    return SessionInfo(
        user=UserOut.model_validate(user),
        firm=FirmOut.model_validate(firm),
        csrf_token=csrf_token,
    )


@router.post("/login", response_model=SessionInfo)
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> SessionInfo:
    try:
        user = auth_service.authenticate(
            db, body.email, body.password, _client_ip(request), settings
        )
    except RateLimited as exc:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many failed attempts. Please try again later.",
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from exc
    except InvalidCredentials:
        # The failure row must survive: commit *before* raising, because the DB dependency
        # rolls back anything uncommitted when an exception propagates.
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password") from None

    _, token = auth_service.create_session(db, user, settings)
    firm = db.get(Firm, user.firm_id)
    assert firm is not None  # guaranteed by the users.firm_id foreign key
    db.commit()

    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        max_age=settings.session_absolute_timeout_days * 86400,
        httponly=True,  # not readable by JavaScript, so XSS cannot steal the session
        secure=settings.cookie_secure_effective,
        samesite="lax",
        path="/",
    )
    csrf = derive_csrf_token(token, settings.secret_key.get_secret_value())
    return _session_info(user, firm, csrf)


@router.get("/me", response_model=SessionInfo)
def me(ctx: CurrentUser) -> SessionInfo:
    return _session_info(ctx.user, ctx.firm, ctx.csrf_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(ctx: CurrentUser, response: Response, db: Annotated[Session, Depends(get_db)]) -> None:
    auth_service.revoke_session(ctx.session)
    db.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")
