"""
WooCommerce Webhook Order Adapter.
Parses official WooCommerce `order.created` REST webhook payloads into OrderModel.
"""
from typing import Any, Dict, List
from app.core.exceptions import StorePayloadValidationError
from app.core.security import normalize_egyptian_phone
from app.models.order import CartItem, OrderModel, OrderStatus
from app.services.store_adapters.base_adapter import BaseStoreAdapter


class WooCommerceOrderAdapter(BaseStoreAdapter):
    platform_name = "woocommerce"

    def parse_order(self, payload: Dict[str, Any]) -> OrderModel:
        if not isinstance(payload, dict):
            raise StorePayloadValidationError("WooCommerce payload must be a JSON object.")

        raw_id = payload.get("id") or payload.get("number")
        if not raw_id:
            raise StorePayloadValidationError("WooCommerce payload missing order 'id'.")

        billing = payload.get("billing") or {}
        shipping = payload.get("shipping") or {}

        raw_phone = billing.get("phone") or shipping.get("phone") or payload.get("customer_phone")
        if not raw_phone:
            raise StorePayloadValidationError("WooCommerce order is missing billing/shipping phone.")

        normalized_phone = normalize_egyptian_phone(str(raw_phone))

        first_name = shipping.get("first_name") or billing.get("first_name") or ""
        last_name = shipping.get("last_name") or billing.get("last_name") or ""
        customer_name = f"{first_name} {last_name}".strip() or "عميلنا العزيز"

        addr_parts = [
            shipping.get("address_1") or billing.get("address_1") or "",
            shipping.get("address_2") or billing.get("address_2") or "",
            shipping.get("city") or billing.get("city") or "",
            shipping.get("state") or billing.get("state") or "",
        ]
        shipping_address = "، ".join(p.strip() for p in addr_parts if p and p.strip()) or "غير محدد"

        line_items = payload.get("line_items") or []
        if not line_items:
            raise StorePayloadValidationError("WooCommerce order must contain at least one line_item.")

        cart_items: List[CartItem] = []
        for idx, item in enumerate(line_items, start=1):
            qty = int(item.get("quantity", 1))
            if "price" in item and item["price"] is not None:
                unit_price = float(item["price"])
            elif "total" in item and qty > 0:
                unit_price = round(float(item["total"]) / qty, 2)
            else:
                unit_price = 0.0

            cart_items.append(
                CartItem(
                    product_id=str(item.get("product_id") or f"WC-ITEM-{idx}"),
                    name=str(item.get("name") or f"منتج {idx}"),
                    quantity=qty,
                    unit_price=unit_price,
                )
            )

        total_raw = payload.get("total")
        total_amount = float(total_raw) if total_raw is not None else round(sum(i.subtotal for i in cart_items), 2)

        return OrderModel(
            store_order_id=f"WC-{raw_id}",
            customer_name=customer_name,
            customer_phone=normalized_phone,
            shipping_address=shipping_address,
            cart_items=cart_items,
            total_amount=total_amount,
            status=OrderStatus.PENDING_CONTACT,
            platform=self.platform_name,
        )
