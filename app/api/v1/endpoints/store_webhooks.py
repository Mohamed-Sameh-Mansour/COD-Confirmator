"""
Store Webhooks & CSV Upload Endpoints (Section 4 Stage 1 of PDF Specification).
Routes:
- `POST /api/webhooks/store` -> Auto-detects or accepts `?platform=shopify|woocommerce|custom_json`
- `POST /api/webhooks/store/csv` -> Accepts raw CSV body or file upload for bulk order ingestion
"""
import json
from typing import Optional
from fastapi import APIRouter, Depends, Header, Query, Request, UploadFile, File
from app.api.deps import ServiceContainer, get_container
from app.core.exceptions import StorePayloadValidationError
from app.core.security import verify_store_signature
from app.services.store_adapters.adapter_factory import StoreAdapterFactory

router = APIRouter(prefix="/api/webhooks", tags=["Store Webhooks & Order Ingestion"])


@router.post("/store")
async def receive_store_webhook(
    request: Request,
    platform: Optional[str] = Query(default=None, description="shopify, woocommerce, or custom_json"),
    x_shopify_hmac_sha256: Optional[str] = Header(default=None),
    x_wc_webhook_signature: Optional[str] = Header(default=None),
    x_webhook_token: Optional[str] = Header(default=None),
    svc: ServiceContainer = Depends(get_container),
):
    """
    Stage 1 Endpoint: Receives order webhook from Shopify, WooCommerce, or Custom JSON,
    verifies HMAC/Token signature, stores order in `Orders` table as `PENDING_CONTACT`,
    scores its risk (customer history + address quality), then routes it:
    HIGH -> MANUAL_CALL (employee phones the customer) | LOW / MEDIUM -> throttled welcome WhatsApp message via OpenWA.
    """
    raw_body = await request.body()
    try:
        payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    except Exception as exc:
        raise StorePayloadValidationError(f"Invalid JSON payload: {exc}") from exc

    adapter = StoreAdapterFactory.get_adapter(platform=platform, payload=payload)
    detected_platform = adapter.platform_name

    # Verify HMAC signature according to platform
    if detected_platform == "shopify":
        verify_store_signature(
            raw_body,
            x_shopify_hmac_sha256,
            svc.cfg.SHOPIFY_WEBHOOK_SECRET,
            platform="shopify",
            dev_mode_skip=svc.cfg.DEV_MODE_SKIP_SIGNATURE,
        )
    elif detected_platform == "woocommerce":
        verify_store_signature(
            raw_body,
            x_wc_webhook_signature,
            svc.cfg.WOOCOMMERCE_WEBHOOK_SECRET,
            platform="woocommerce",
            dev_mode_skip=svc.cfg.DEV_MODE_SKIP_SIGNATURE,
        )
    else:
        verify_store_signature(
            raw_body,
            x_webhook_token,
            svc.cfg.CUSTOM_WEBHOOK_TOKEN,
            platform="custom",
            dev_mode_skip=svc.cfg.DEV_MODE_SKIP_SIGNATURE,
        )

    parsed_orders = adapter.parse_batch(payload)
    saved_orders = []
    dispatch_results = []

    for idx, order_model in enumerate(parsed_orders):
        saved = svc.order_repo.create(order_model)
        dispatch_res = svc.risk_service.process_new_order(saved.id, queue_position=idx)
        refreshed = svc.order_repo.get_by_id(saved.id)
        saved_orders.append(refreshed.to_dict())
        dispatch_results.append(dispatch_res)

    return {
        "status": "success",
        "platform": detected_platform,
        "ingested_count": len(saved_orders),
        "orders": saved_orders,
        "queued_tasks": dispatch_results,
    }


@router.post("/store/csv")
async def upload_orders_csv(
    request: Request,
    file: Optional[UploadFile] = File(default=None),
    svc: ServiceContainer = Depends(get_container),
):
    """
    Ingests a batch of orders from an uploaded CSV file or raw text/csv request body.
    """
    if file is not None:
        raw_bytes = await file.read()
    else:
        raw_bytes = await request.body()
        # Support JSON wrapper {"csv_content": "..."} from dashboard UI
        if raw_bytes.strip().startswith(b"{"):
            try:
                data = json.loads(raw_bytes.decode("utf-8"))
                raw_bytes = str(data.get("csv_content", "")).encode("utf-8")
            except Exception:
                pass

    adapter = StoreAdapterFactory.get_adapter(platform="csv")
    parsed_orders = adapter.parse_batch(raw_bytes)

    saved_orders = []
    dispatch_results = []
    for idx, order_model in enumerate(parsed_orders):
        saved = svc.order_repo.create(order_model)
        dispatch_res = svc.risk_service.process_new_order(saved.id, queue_position=idx)
        refreshed = svc.order_repo.get_by_id(saved.id)
        saved_orders.append(refreshed.to_dict())
        dispatch_results.append(dispatch_res)

    return {
        "status": "success",
        "platform": "csv_upload",
        "ingested_count": len(saved_orders),
        "orders": saved_orders,
        "queued_tasks": dispatch_results,
    }
