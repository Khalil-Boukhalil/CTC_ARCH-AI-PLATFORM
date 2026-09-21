import os
from pathlib import Path

import httpx
from dotenv import load_dotenv
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from platform_roles import is_superadmin


BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

bearer_scheme = HTTPBearer(auto_error=False)


def _authentication_error(detail="Invalid or expired authentication"):
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def authenticate_token(token: str):
    """Validate a bearer token against Open WebUI and return its user identity."""
    if not token:
        raise _authentication_error("Authentication required")

    openwebui_url = os.getenv("OPENWEBUI_BASE_URL")
    if not openwebui_url:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Open WebUI authentication is not configured",
        )

    try:
        response = httpx.get(
            f"{openwebui_url.rstrip('/')}/api/v1/auths/",
            headers={"Authorization": f"Bearer {token}"},
            timeout=5.0,
        )
    except httpx.RequestError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Open WebUI authentication service is unavailable",
        ) from error

    if response.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN):
        raise _authentication_error()

    if response.status_code != status.HTTP_200_OK:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Open WebUI authentication service returned an unexpected response",
        )

    try:
        user = response.json()
        user_id = user["id"]
        user["role"]
    except (ValueError, KeyError, TypeError) as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Open WebUI authentication response is invalid",
        ) from error

    if not user_id:
        raise _authentication_error("Invalid authentication identity")
    return user


def require_authenticated_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
):
    token = None
    if credentials is not None and credentials.scheme.lower() == "bearer":
        token = credentials.credentials
    elif request.cookies.get("token"):
        token = request.cookies.get("token")

    if not token:
        raise _authentication_error("Authentication required")

    user = authenticate_token(token)
    request.state.openwebui_token = token
    request.state.openwebui_user = user
    return user


def require_admin_user(
    request: Request,
    user=Depends(require_authenticated_user),
):
    if user.get("role") != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Open WebUI administrator role required",
        )

    return user


def require_superadmin_user(
    user=Depends(require_admin_user),
):
    """Require both a live Open WebUI admin role and the CTC SUPERADMIN grant."""
    try:
        allowed = is_superadmin(user.get("id"))
    except Exception as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="SUPERADMIN authorization store is unavailable",
        ) from error
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="CTC SUPERADMIN role required",
        )
    return user
