import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.dependencies import AdminUser, CurrentUser
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.schemas.user import PasswordChange, PasswordReset, UserCreate, UserDetail, UserUpdate
from app.services import users as service
from app.services.auth import RateLimited
from app.services.users import EmailTaken, RuleViolation, UserNotFound, WrongCurrentPassword

router = APIRouter(tags=["users"])
Db = Annotated[Session, Depends(get_db)]

NOT_FOUND = HTTPException(status.HTTP_404_NOT_FOUND, "User not found")


def _invalid(exc: ValueError) -> HTTPException:
    return HTTPException(422, str(exc))


@router.get("/users", response_model=list[UserDetail])
def list_(ctx: CurrentUser, db: Db) -> list[UserDetail]:
    return [UserDetail.model_validate(u) for u in service.list_users(db, ctx.firm_id)]


@router.post("/users", response_model=UserDetail, status_code=status.HTTP_201_CREATED)
def create(body: UserCreate, ctx: AdminUser, db: Db) -> UserDetail:
    try:
        user = service.create_user(db, ctx.firm_id, ctx.user, body)
    except ValueError as exc:
        raise _invalid(exc) from None
    except EmailTaken:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "That email address is already registered"
        ) from None
    db.commit()
    return UserDetail.model_validate(user)


@router.patch("/users/{user_id}", response_model=UserDetail)
def update(user_id: uuid.UUID, body: UserUpdate, ctx: AdminUser, db: Db) -> UserDetail:
    try:
        user = service.update_user(db, ctx.firm_id, ctx.user, user_id, body)
    except UserNotFound:
        raise NOT_FOUND from None
    except RuleViolation as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    db.commit()
    return UserDetail.model_validate(user)


@router.post("/users/{user_id}/reset-password", status_code=status.HTTP_204_NO_CONTENT)
def reset_password(user_id: uuid.UUID, body: PasswordReset, ctx: AdminUser, db: Db) -> None:
    try:
        service.reset_password(db, ctx.firm_id, ctx.user, user_id, body.new_password)
    except UserNotFound:
        raise NOT_FOUND from None
    except RuleViolation as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    except ValueError as exc:
        raise _invalid(exc) from None
    db.commit()


@router.post("/auth/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    body: PasswordChange,
    request: Request,
    ctx: CurrentUser,
    db: Db,
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    ip = request.client.host if request.client else "unknown"
    try:
        service.change_own_password(
            db, ctx.user, ctx.session.id, body.current_password, body.new_password, ip, settings
        )
    except RateLimited as exc:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many failed attempts. Please try again later.",
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from exc
    except WrongCurrentPassword:
        db.commit()  # keep the recorded failure (the DB dependency rolls back on exceptions)
        # 400, not 401: the frontend treats 401 as "session expired" and would log the user out.
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is incorrect") from None
    except ValueError as exc:
        raise _invalid(exc) from None
    db.commit()
