"""
Shopify Webhook Order Adapter.
Parses official Shopify `orders/create` webhook payloads into OrderModel.
"""
from typing import Any, Dict, List
from app.core.exceptions import StorePayloadValidationError
from app.core.security import normalize_egyptian_phone
from app.models.order import CartItem, OrderModel, OrderStatus
from app.services.store_adapters.base_adapter import BaseStoreAdapter


class ShopifyOrderAdapter(BaseStoreAdapter):
    platform_name = "shopify"

    def parse_order(self, payload: Dict[str, Any]) -> OrderModel:
        if not isinstance(payload, dict):
            raise StorePayloadValidationError("Shopify payload must be a JSON object.")

        raw_id = payload.get("id") or payload.get("order_number") or payload.get("name")
        if not raw_id:
            raise StorePayloadValidationError("Shopify payload missing 'id' or 'order_number'.")

        shipping = payload.get("shipping_address") or {}
        customer = payload.get("customer") or {}
        billing = payload.get("billing_address") or {}

        # Extract phone from shipping, customer, billing, or top-level
        raw_phone = (
            shipping.get("phone")
            or payload.get("phone")
            or customer.get("phone")
            or billing.get("phone")
        )
        if not raw_phone:
            raise StorePayloadValidationError("Shopify order is missing customer phone number.")

        normalized_phone = normalize_egyptian_phone(str(raw_phone))

        # Extract customer name
        first_name = shipping.get("first_name") or customer.get("first_name") or ""
        last_name = shipping.get("last_name") or customer.get("last_name") or ""
        customer_name = f"{first_name} {last_name}".strip() or shipping.get("name") or "عميلنا العزيز"

        # Extract address
        addr_parts = [
            shipping.get("address1") or "",
            shipping.get("address2") or "",
            shipping.get("city") or "",
            shipping.get("province") or "",
        ]
        shipping_address = "، ".join(p.strip() for p in addr_parts if p and p.strip()) or "غير محدد"

        # Extract line items
        line_items = payload.get("line_items") or []
        if not line_items:
            raise StorePayloadValidationError("Shopify order must contain at least one line_item.")

        cart_items: List[CartItem] = []
        for idx, item in enumerate(line_items, start=1):
            cart_items.append(
                CartItem(
                    product_id=str(item.get("product_id") or item.get("variant_id") or f"SH-ITEM-{idx}"),
                    name=str(item.get("title") or item.get("name") or f"منتج {idx}"),
                    quantity=int(item.get("quantity", 1)),
                    unit_price=float(item.get("price", 0.0)),
                )
            )

        total_price = payload.get("total_price") or payload.get("current_total_price")
        if total_price is not None:
            total_amount = float(total_price)
        else:
            total_amount = round(sum(i.subtotal for i in cart_items), 2)

        return OrderModel(
            store_order_id=f"SH-{raw_id}",
            customer_name=customer_name,
            customer_phone=normalized_phone,
            shipping_address=shipping_address,
            cart_items=cart_items,
            total_amount=total_amount,
            status=OrderStatus.PENDING_CONTACT,
            platform=self.platform_name,
        )
