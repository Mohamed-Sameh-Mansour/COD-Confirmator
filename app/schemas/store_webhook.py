"""
Pydantic Schemas for Store Webhooks & Order Payloads (Shopify, WooCommerce, Custom JSON, CSV).
Compatible with Pydantic v1.10+ and v2+.
"""
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class CustomCartItemSchema(BaseModel):
    product_id: str = Field(default="ITEM-1")
    name: str
    quantity: int = Field(default=1, ge=1)
    unit_price: float = Field(default=0.0, ge=0.0)


class CustomOrderWebhookSchema(BaseModel):
    store_order_id: str
    customer_name: str = Field(default="عميلنا العزيز")
    customer_phone: str
    shipping_address: str = Field(default="غير محدد")
    cart_items: List[CustomCartItemSchema] = Field(default_factory=list)
    total_amount: Optional[float] = None
    shipping_fee: float = Field(default=0.0, ge=0.0)


class StoreIngestionResponseSchema(BaseModel):
    status: str
    platform: str
    ingested_count: int
    orders: List[Dict[str, Any]]
    queued_tasks: List[Dict[str, Any]]
