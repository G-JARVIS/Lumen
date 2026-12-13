from fastapi import APIRouter

from lumen_api.api.routes.admin import router as admin_router
from lumen_api.api.routes.analytics import router as analytics_router
from lumen_api.api.routes.audit import router as audit_router
from lumen_api.api.routes.auth import router as auth_router
from lumen_api.api.routes.budgets import router as budgets_router
from lumen_api.api.routes.categories import router as categories_router
from lumen_api.api.routes.demo import router as demo_router
from lumen_api.api.routes.goals import router as goals_router
from lumen_api.api.routes.health import router as health_router
from lumen_api.api.routes.imports import router as imports_router
from lumen_api.api.routes.ingestion import router as ingestion_router
from lumen_api.api.routes.insights import router as insights_router
from lumen_api.api.routes.ml import router as ml_router
from lumen_api.api.routes.model_health import router as model_health_router
from lumen_api.api.routes.notifications import router as notifications_router
from lumen_api.api.routes.transactions import router as transactions_router
from lumen_api.api.routes.wallets import router as wallets_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(auth_router)
api_router.include_router(wallets_router)
api_router.include_router(categories_router)
api_router.include_router(transactions_router)
api_router.include_router(budgets_router)
api_router.include_router(goals_router)
api_router.include_router(analytics_router)
api_router.include_router(notifications_router)
api_router.include_router(ingestion_router)
api_router.include_router(imports_router)
api_router.include_router(ml_router)
api_router.include_router(insights_router)
api_router.include_router(demo_router)
api_router.include_router(admin_router)
api_router.include_router(model_health_router)
api_router.include_router(audit_router)
