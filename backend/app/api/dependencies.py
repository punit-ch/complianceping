"""Authentication, CSRF and role dependencies.

`get_auth_context` is the single door to every protected endpoint, and it enforces CSRF on
every state-changing method, so a new endpoint cannot forget to.
"""

import uuid
from dataclasses import dataclass
from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import derive_csrf_token, tokens_match
from app.db.session import get_db
from app.models import AuthSession, Firm, Role, User
from app.services.auth import resolve_session

SESSION_COOKIE = "cp_session"
CSRF_HEADER = "X-CSRF-Token"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


@dataclass(frozen=True)
class AuthContext:
    user: User
    firm: Firm
    session: AuthSession
    csrf_token: str

    @property
    def firm_id(self) -> uuid.UUID:
        """Every tenant query must filter on this. Never trust a firm id from the client."""
        return self.firm.id


def get_auth_context(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    session_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
) -> AuthContext:
    unauthorized = HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    if not session_token:
        raise unauthorized
    resolved = resolve_session(db, session_token, settings)
    if resolved is None:
        raise unauthorized

    csrf_token = derive_csrf_token(session_token, settings.secret_key.get_secret_value())
    if request.method not in SAFE_METHODS:
        supplied = request.headers.get(CSRF_HEADER, "")
        if not supplied or not tokens_match(supplied, csrf_token):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "CSRF token missing or invalid")

    db.commit()  # persists the throttled last_seen_at touch
    return AuthContext(
        user=resolved.user, firm=resolved.firm, session=resolved.session, csrf_token=csrf_token
    )


CurrentUser = Annotated[AuthContext, Depends(get_auth_context)]


def require_admin(ctx: CurrentUser) -> AuthContext:
    if ctx.user.role != Role.ADMIN:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Administrator access required")
    return ctx


AdminUser = Annotated[AuthContext, Depends(require_admin)]
