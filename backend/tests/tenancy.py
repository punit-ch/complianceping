"""Reusable multi-tenant test harness.

`tenants` gives two complete firms (admin + staff each) and an API client logged in as each
user. Every new tenant-owned resource should get a cross-firm test built on this.
"""

from dataclasses import dataclass

from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy.orm import Session

from app.api.dependencies import CSRF_HEADER, SESSION_COOKIE
from app.core.config import get_settings
from app.core.security import derive_csrf_token
from app.main import app
from app.models import Firm, Role, User
from app.services.auth import create_session
from tests.factories import make_firm, make_user


class AuthedClient:
    """HTTP client logged in as one user; adds the CSRF header to state-changing calls."""

    def __init__(self, db: Session, user: User) -> None:
        _, token = create_session(db, user, get_settings())
        self._http = TestClient(app)
        self._http.cookies.set(SESSION_COOKIE, token)
        self._csrf = derive_csrf_token(token, get_settings().secret_key.get_secret_value())

    def request(self, method: str, path: str, **kwargs: object) -> Response:
        headers = dict(kwargs.pop("headers", {}) or {})  # type: ignore[call-overload]
        if method.upper() not in {"GET", "HEAD", "OPTIONS"}:
            headers[CSRF_HEADER] = self._csrf
        return self._http.request(method, path, headers=headers, **kwargs)  # type: ignore[arg-type]

    def get(self, path: str, **kw: object) -> Response:
        return self.request("GET", path, **kw)

    def post(self, path: str, **kw: object) -> Response:
        return self.request("POST", path, **kw)

    def patch(self, path: str, **kw: object) -> Response:
        return self.request("PATCH", path, **kw)


@dataclass
class Tenant:
    firm: Firm
    admin: User
    staff: User
    api: AuthedClient  # logged in as the admin
    staff_api: AuthedClient  # logged in as the staff member


@dataclass
class Tenants:
    a: Tenant
    b: Tenant


def build_tenant(db: Session, label: str) -> Tenant:
    firm = make_firm(db, f"Firm {label}")
    admin = make_user(db, firm, f"admin-{label.lower()}@example.test", Role.ADMIN)
    staff = make_user(db, firm, f"staff-{label.lower()}@example.test", Role.STAFF)
    return Tenant(firm, admin, staff, AuthedClient(db, admin), AuthedClient(db, staff))
