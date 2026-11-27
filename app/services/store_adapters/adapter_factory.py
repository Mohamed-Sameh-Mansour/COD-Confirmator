"""
Store Adapter Factory & Auto-Detector.
Routes incoming payloads to Shopify, WooCommerce, Custom JSON, or CSV Adapter automatically or explicitly.
"""
from typing import Any, Dict, List, Optional
from app.core.exceptions import StorePayloadValidationError
from app.models.order import OrderModel
from app.services.store_adapters.base_adapter import BaseStoreAdapter
from app.services.store_adapters.shopify_adapter import ShopifyOrderAdapter
from app.services.store_adapters.woocommerce_adapter import WooCommerceOrderAdapter
from app.services.store_adapters.custom_json_adapter import CustomJSONOrderAdapter
from app.services.store_adapters.csv_adapter import CSVOrderAdapter


class StoreAdapterFactory:
    """Resolves the appropriate StoreAdapter by explicit platform name or payload structure inspection."""

    _ADAPTERS: Dict[str, BaseStoreAdapter] = {
        "shopify": ShopifyOrderAdapter(),
        "woocommerce": WooCommerceOrderAdapter(),
        "custom": CustomJSONOrderAdapter(),
        "custom_json": CustomJSONOrderAdapter(),
        "csv": CSVOrderAdapter(),
        "csv_upload": CSVOrderAdapter(),
    }

    @classmethod
    def get_adapter(cls, platform: Optional[str] = None, payload: Any = None) -> BaseStoreAdapter:
        if platform:
            key = platform.strip().lower()
            if key in cls._ADAPTERS:
                return cls._ADAPTERS[key]
            raise StorePayloadValidationError(f"Unsupported store platform '{platform}'.")

        # Auto-detect from payload structure
        if isinstance(payload, (str, bytes)):
            return cls._ADAPTERS["csv"]
        if isinstance(payload, list):
            return cls._ADAPTERS["custom_json"]
        if isinstance(payload, dict):
            if "store_order_id" in payload or "orders" in payload or "cart_items" in payload:
                return cls._ADAPTERS["custom_json"]
            if "line_items" in payload and ("shipping_address" in payload or "current_total_price" in payload or "order_number" in payload):
                return cls._ADAPTERS["shopify"]
            if "line_items" in payload and ("billing" in payload or "shipping" in payload):
                return cls._ADAPTERS["woocommerce"]
            return cls._ADAPTERS["custom_json"]

        raise StorePayloadValidationError("Could not detect store adapter for the given payload type.")

    @classmethod
    def ingest_payload(cls, payload: Any, platform: Optional[str] = None) -> List[OrderModel]:
        adapter = cls.get_adapter(platform=platform, payload=payload)
        return adapter.parse_batch(payload)
