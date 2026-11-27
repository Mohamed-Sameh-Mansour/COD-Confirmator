"""
Custom JSON Order Adapter.
Supports both single custom order objects and batch arrays of orders.
"""
from typing import Any, Dict, List, Union
from app.core.exceptions import StorePayloadValidationError
from app.core.security import normalize_egyptian_phone
from app.models.order import CartItem, OrderModel, OrderStatus
from app.services.store_adapters.base_adapter import BaseStoreAdapter


class CustomJSONOrderAdapter(BaseStoreAdapter):
    platform_name = "custom_json"

    def parse_order(self, payload: Dict[str, Any]) -> OrderModel:
        if not isinstance(payload, dict):
            raise StorePayloadValidationError("Custom JSON order must be a dictionary.")

        store_order_id = str(payload.get("store_order_id") or payload.get("order_id") or "").strip()
        if not store_order_id:
            raise StorePayloadValidationError("Custom JSON order is missing 'store_order_id'.")

        raw_phone = payload.get("customer_phone") or payload.get("phone")
        if not raw_phone:
            raise StorePayloadValidationError("Custom JSON order is missing 'customer_phone'.")

        normalized_phone = normalize_egyptian_phone(str(raw_phone))
        customer_name = str(payload.get("customer_name") or payload.get("name") or "عميلنا العزيز").strip()
        shipping_address = str(payload.get("shipping_address") or payload.get("address") or "غير محدد").strip()

        raw_items = payload.get("cart_items") or payload.get("items") or []
        if not raw_items and payload.get("product_name"):
            raw_items = [
                {
                    "product_id": payload.get("product_id", "CUST-1"),
                    "name": payload["product_name"],
                    "quantity": int(payload.get("quantity", 1)),
                    "unit_price": float(payload.get("unit_price", payload.get("total_amount", 0.0))),
                }
            ]

        if not raw_items:
            raise StorePayloadValidationError("Custom JSON order must include 'cart_items' or 'product_name'.")

        cart_items: List[CartItem] = []
        for idx, item in enumerate(raw_items, start=1):
            cart_items.append(
                CartItem(
                    product_id=str(item.get("product_id") or f"CUST-ITEM-{idx}"),
                    name=str(item.get("name") or item.get("product_name") or f"منتج {idx}"),
                    quantity=int(item.get("quantity", 1)),
                    unit_price=float(item.get("unit_price", item.get("price", 0.0))),
                )
            )

        shipping_fee = float(payload.get("shipping_fee", 0.0))
        if payload.get("total_amount") is not None:
            total_amount = float(payload["total_amount"])
        else:
            total_amount = round(sum(i.subtotal for i in cart_items) + shipping_fee, 2)

        return OrderModel(
            store_order_id=store_order_id,
            customer_name=customer_name,
            customer_phone=normalized_phone,
            shipping_address=shipping_address,
            cart_items=cart_items,
            total_amount=total_amount,
            status=OrderStatus.PENDING_CONTACT,
            platform=self.platform_name,
        )

    def parse_batch(self, payload: Union[Dict[str, Any], List[Dict[str, Any]]]) -> List[OrderModel]:
        if isinstance(payload, list):
            if not payload:
                raise StorePayloadValidationError("Custom JSON batch list cannot be empty.")
            return [self.parse_order(item) for item in payload]
        if isinstance(payload, dict) and "orders" in payload and isinstance(payload["orders"], list):
            if not payload["orders"]:
                raise StorePayloadValidationError("Custom JSON 'orders' array cannot be empty.")
            return [self.parse_order(item) for item in payload["orders"]]
        return [self.parse_order(payload)]
