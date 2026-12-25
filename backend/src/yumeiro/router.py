from fastapi import APIRouter

from yumeiro.core.health import health_router

api_v1_router = APIRouter(prefix="/api/v1")

root_router = APIRouter()
root_router.include_router(health_router)
root_router.include_router(api_v1_router)
