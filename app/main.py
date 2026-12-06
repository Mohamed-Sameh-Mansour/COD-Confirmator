"""
Main FastAPI Application Entrypoint for COD Confirmator V3.0 (OpenWA Edition).
Initializes the SQLite/PostgreSQL schema, seeds Egyptian store policies for RAG,
mounts the Beautiful UI AI-Native SaaS Dashboard at `/`, and registers all REST & Webhook routers.
"""
from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from app.api.deps import container
from app.api.v1.endpoints import health, orders_admin, store_webhooks, whatsapp_webhooks
from app.core.config import settings
from app.core.exceptions import CODConfirmatorError

DASHBOARD_HTML_PATH = Path(__file__).parent / "frontend" / "templates" / "dashboard.html"


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description=(
            "نظام تأكيد طلبات الدفع عند الاستلام (COD Confirmator V3.0) المتكامل مع بوابة OpenWA، "
            "Groq Whisper-Large-V3 لتفريغ الصوتيات باللهجة المصرية، ووكيل الذكاء الاصطناعي الهجين (Gemini 2.5 Flash + Groq Llama-3.3)."
        ),
        docs_url="/docs",
        redoc_url="/redoc",
    )

    # Initialize database schema and seed default store policies on startup
    container.db.init_schema()
    if not container.knowledge_repo.list_all():
        container.knowledge_repo.seed_default_egyptian_store_policies()

    @app.exception_handler(CODConfirmatorError)
    async def cod_exception_handler(request: Request, exc: CODConfirmatorError):
        return JSONResponse(status_code=exc.status_code, content=exc.to_dict())

    @app.get("/", response_class=HTMLResponse, tags=["Beautiful UI SaaS Dashboard"])
    async def serve_beautiful_ui_dashboard():
        return HTMLResponse(content=DASHBOARD_HTML_PATH.read_text(encoding="utf-8"))

    app.include_router(health.router)
    app.include_router(store_webhooks.router)
    app.include_router(whatsapp_webhooks.router)
    app.include_router(orders_admin.router)

    return app


app = create_app()
