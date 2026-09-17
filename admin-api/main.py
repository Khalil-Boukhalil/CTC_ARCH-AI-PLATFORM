from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request

from analytics import build_model_usage
from auth import require_admin_user
from collaboration import router as collaboration_router
from costs import router as costs_router
from collaboration_v3 import admin_router as collaboration_admin_router, router as collaboration_v3_router
from database import get_model_usage_rows, get_openwebui_users, get_usage_by_user


app = FastAPI(title="CTC-ARCH Admin Usage API", root_path="/admin-api")

admin_router = APIRouter(
    prefix="/admin",
    dependencies=[Depends(require_admin_user)],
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


app.include_router(admin_router)
app.include_router(collaboration_router)
app.include_router(collaboration_v3_router)
app.include_router(collaboration_admin_router)
app.include_router(costs_router)
