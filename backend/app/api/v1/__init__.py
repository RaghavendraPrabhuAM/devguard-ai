from fastapi import APIRouter

from app.api.v1 import auth, github, guidelines, repositories, reviews, webhooks

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(github.router)
api_router.include_router(guidelines.router)
api_router.include_router(repositories.router)
api_router.include_router(reviews.router)
api_router.include_router(webhooks.router)
