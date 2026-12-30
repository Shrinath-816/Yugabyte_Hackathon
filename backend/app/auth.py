"""API token authentication dependency for FastAPI routes."""

import hmac

from fastapi import Header, HTTPException, Query, status

from app.config import get_settings


def _extract_bearer(authorization: str | None) -> str | None:
    if not authorization:
        return None
    parts = authorization.split()
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1]
    return None


async def require_token(
    authorization: str | None = Header(None),
    token: str | None = Query(None),
) -> None:
    """Accept Bearer <APP_API_TOKEN> header or ?token=<APP_API_TOKEN> query param."""
    expected = get_settings().APP_API_TOKEN
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing token",
        )

    bearer_token = _extract_bearer(authorization)
    if bearer_token and hmac.compare_digest(bearer_token, expected):
        return
    if token and hmac.compare_digest(token, expected):
        return

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or missing token",
    )
