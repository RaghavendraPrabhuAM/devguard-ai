from fastapi import APIRouter

from app.api.v1 import auth, repositories, reviews

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(repositories.router)
api_router.include_router(reviews.router)
