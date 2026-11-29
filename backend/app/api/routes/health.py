import logging

from fastapi import APIRouter, Depends, Response
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app import __version__
from app.db.session import get_db

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


@router.get("/health/live")
def live() -> dict[str, str]:
    """Process is up. Does not touch the database."""
    return {"status": "ok", "version": __version__}


@router.get("/health/ready")
def ready(response: Response, db: Session = Depends(get_db)) -> dict[str, str]:
    """Process can serve traffic: the database answers. Point the host's health check here."""
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        logger.exception("readiness check failed")
        response.status_code = 503
        return {"status": "unavailable"}  # no internal details in the response
    return {"status": "ok"}
