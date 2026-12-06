"""
Health, Readiness & OpenWA Gateway Probe Endpoints.
"""
from fastapi import APIRouter, Depends
from app.api.deps import ServiceContainer, get_container

router = APIRouter(tags=["System Health & OpenWA Gateway Status"])


@router.get("/health")
def health_check(svc: ServiceContainer = Depends(get_container)):
    issues = svc.cfg.validate_config()
    return {
        "status": "healthy" if not issues else "degraded",
        "app_name": svc.cfg.APP_NAME,
        "version": svc.cfg.APP_VERSION,
        "database_backend": svc.db.backend,
        "openwa_engine": svc.cfg.OPENWA_ENGINE_TYPE,
        "queue_mode": svc.cfg.QUEUE_MODE,
        "config_issues": issues,
    }
