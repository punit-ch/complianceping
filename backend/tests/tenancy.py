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

    def __init__(self, db: Session, user: User, http_client: TestClient | None = None) -> None:
        _, token = create_session(db, user, get_settings())
        self._http = http_client or TestClient(app)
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

    def delete(self, path: str, **kw: object) -> Response:
        return self.request("DELETE", path, **kw)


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


def build_tenant(
    db: Session, label: str, unique_suffix: str | None = None, http_client: TestClient | None = None
) -> Tenant:
    firm = make_firm(db, f"Firm {label}")
    suffix = unique_suffix
    suffix_part = f"-{suffix}" if suffix else ""
    admin = make_user(db, firm, f"admin-{label.lower()}{suffix_part}@example.test", Role.ADMIN)
    staff = make_user(db, firm, f"staff-{label.lower()}{suffix_part}@example.test", Role.STAFF)
    # Use the provided http_client (which has the get_db override) for both AuthedClients
    # to share the same database session. Create separate TestClient instances for each
    # user so they have independent cookie jars.
    if http_client is None:
        http_client = TestClient(app)
    # Create separate TestClient instances that share the app override but have independent
    # cookie jars.
    from fastapi.testclient import TestClient as TestClientClass

    admin_client = TestClientClass(app)
    staff_client = TestClientClass(app)
    # Copy the dependency overrides from the provided client
    admin_client.app.dependency_overrides = http_client.app.dependency_overrides.copy()
    staff_client.app.dependency_overrides = http_client.app.dependency_overrides.copy()
    return Tenant(
        firm,
        admin,
        staff,
        AuthedClient(db, admin, admin_client),
        AuthedClient(db, staff, staff_client),
    )
