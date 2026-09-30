from fastapi import APIRouter

from app.api.routes import jobs, knowledge, rag, requirements, system

api_router = APIRouter(prefix="/api")
api_router.include_router(system.router)
api_router.include_router(knowledge.router)
api_router.include_router(requirements.router)
api_router.include_router(jobs.router)
api_router.include_router(rag.router)
