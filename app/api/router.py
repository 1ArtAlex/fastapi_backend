from fastapi import APIRouter

from app.api.routes import approval_requests, health


api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(
    approval_requests.router,
    prefix="/api/v1/workspaces/{workspace_id}/approval-requests",
)
