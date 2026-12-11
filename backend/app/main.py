"""FastAPI application entry point."""

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.auth import router as auth_router
from app.api.dashboard import router as dashboard_router
from app.api.generator import router as generator_router
from app.api.health import router as health_router
from app.api.harmonization import router as harmonization_router
from app.api.ingestion import router as ingestion_router
from app.api.knowledge import router as knowledge_router
from app.api.map import router as map_router
from app.api.quality import router as quality_router
from app.api.reconciliation import router as reconciliation_router
from app.api.reports import router as reports_router
from app.api.simulator import router as simulator_router
from app.api.units import router as units_router
from app.api.workflows import router as workflows_router
from app.core.config import settings
from app.core.telemetry import configure_telemetry

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="Secure API foundation for the Multi-Source Land-Data Harmonization Agent.",
)
origins = [origin.strip() for origin in settings.frontend_origins.split(",") if origin.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(auth_router, prefix=settings.api_v1_prefix)
app.include_router(dashboard_router, prefix=settings.api_v1_prefix)
app.include_router(ingestion_router, prefix=settings.api_v1_prefix)
app.include_router(knowledge_router, prefix=settings.api_v1_prefix)
app.include_router(map_router, prefix=settings.api_v1_prefix)
app.include_router(harmonization_router, prefix=settings.api_v1_prefix)
app.include_router(quality_router, prefix=settings.api_v1_prefix)
app.include_router(reports_router, prefix=settings.api_v1_prefix)
app.include_router(workflows_router, prefix=settings.api_v1_prefix)
app.include_router(generator_router, prefix=settings.api_v1_prefix)
app.include_router(reconciliation_router, prefix=settings.api_v1_prefix)
app.include_router(simulator_router, prefix=settings.api_v1_prefix)
app.include_router(units_router, prefix=settings.api_v1_prefix)
app.include_router(health_router)
configure_telemetry(app)
