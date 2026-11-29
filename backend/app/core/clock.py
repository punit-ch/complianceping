from datetime import UTC, datetime


def utcnow() -> datetime:
    """Current time as a timezone-aware UTC datetime (single place to change/patch)."""
    return datetime.now(UTC)
