import os
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request

from analytics import build_model_usage
from auth import require_admin_user, require_superadmin_user
from collaboration import router as collaboration_router
from costs import router as costs_router
from collaboration_v3 import admin_router as collaboration_admin_router, router as collaboration_v3_router
from database import get_model_usage_rows, get_openwebui_users, get_usage_by_user
from lan_access import router as lan_router
from platform_roles import bootstrap_superadmins, is_superadmin
from video import admin_router as video_admin_router, router as video_router


# Interactive docs and the OpenAPI schema are served only when explicitly
# enabled (development); in production they would publish the admin surface.
_docs_enabled = os.getenv("ADMIN_API_DOCS_ENABLED", "false").strip().lower() in {"1", "true", "yes"}


@asynccontextmanager
async def lifespan(_app):
    # With no configured IDs this is a no-op and existing installations retain
    # their current administrators. A configured but unusable store fails
    # startup instead of silently running without the expected SUPERADMIN.
    bootstrap_superadmins()
    yield


app = FastAPI(
    title="CTC-ARCH Admin Usage API",
    root_path="/admin-api",
    docs_url="/docs" if _docs_enabled else None,
    redoc_url="/redoc" if _docs_enabled else None,
    openapi_url="/openapi.json" if _docs_enabled else None,
    lifespan=lifespan,
)

admin_router = APIRouter(
    prefix="/admin",
    dependencies=[Depends(require_admin_user)],
)

superadmin_router = APIRouter(
    prefix="/admin/superadmin",
    dependencies=[Depends(require_superadmin_user)],
)


@app.get("/")
def health_check():
    return {"status": "CTC-ARCH Admin API running"}


@admin_router.get("/usage")
def admin_usage(request: Request):
    try:
        users = get_openwebui_users(request.state.openwebui_token)
    except Exception as error:
        raise HTTPException(
            status_code=503,
            detail=f"Open WebUI user service unavailable: {error}",
        ) from error

    try:
        usage_by_user = get_usage_by_user()
    except Exception as error:
        raise HTTPException(
            status_code=503,
            detail=f"LiteLLM PostgreSQL database unavailable: {error}",
        ) from error

    result = []
    for user in users:
        usage = usage_by_user.get(user["id"], {})
        result.append(
            {
                "user_id": user["id"],
                "name": user["name"],
                "email": user["email"],
                "role": user["role"],
                "requests": usage.get("requests", 0),
                "input_tokens": usage.get("input_tokens", 0),
                "output_tokens": usage.get("output_tokens", 0),
                "total_tokens": usage.get("total_tokens", 0),
                "cost": usage.get("cost", 0),
            }
        )

    return result


@admin_router.get("/model-usage")
def admin_model_usage(request: Request):
    try:
        users = get_openwebui_users(request.state.openwebui_token)
    except Exception as error:
        raise HTTPException(
            status_code=503,
            detail=f"Open WebUI user service unavailable: {error}",
        ) from error

    try:
        usage_rows = get_model_usage_rows()
    except Exception as error:
        raise HTTPException(
            status_code=503,
            detail=f"LiteLLM PostgreSQL database unavailable: {error}",
        ) from error

    return build_model_usage(users, usage_rows)


@admin_router.get("/platform/access")
def platform_access(request: Request):
    user = request.state.openwebui_user
    try:
        elevated = is_superadmin(user.get("id"))
    except Exception as error:
        raise HTTPException(status_code=503, detail="Platform role store unavailable") from error
    return {
        "user_id": user["id"],
        "openwebui_role": user["role"],
        "platform_role": "SUPERADMIN" if elevated else "ADMIN",
        "is_superadmin": elevated,
    }


@superadmin_router.get("/status")
def superadmin_status(request: Request):
    user = request.state.openwebui_user
    return {
        "status": "active",
        "user_id": user["id"],
        "platform_role": "SUPERADMIN",
    }


app.include_router(admin_router)
app.include_router(superadmin_router)
app.include_router(lan_router)
app.include_router(video_router)
app.include_router(video_admin_router)
app.include_router(collaboration_router)
app.include_router(collaboration_v3_router)
app.include_router(collaboration_admin_router)
app.include_router(costs_router)
