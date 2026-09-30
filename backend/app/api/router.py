from fastapi import APIRouter

from app.api.routes import knowledge, rag, system

api_router = APIRouter(prefix="/api")
api_router.include_router(system.router)
api_router.include_router(knowledge.router)
api_router.include_router(rag.router)
