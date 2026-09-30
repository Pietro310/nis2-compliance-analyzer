from fastapi import APIRouter

from app.api.routes import knowledge, system

api_router = APIRouter(prefix="/api")
api_router.include_router(system.router)
api_router.include_router(knowledge.router)
