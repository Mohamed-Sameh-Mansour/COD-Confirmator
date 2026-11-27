"""
Order Domain Model (Section 6 of PDF Specification: Orders Table).
Fields: id, store_order_id, customer_name, customer_phone, shipping_address,
        cart_items, total_amount, status, platform, reminder_sent, created_at, updated_at.
"""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional


class OrderStatus(str, Enum):
    """Order Confirmation Lifecycle Statuses as specified in the COD Confirmator V3.0 Architecture."""
    PENDING_CONTACT = "PENDING_CONTACT"
    AWAITING_REPLY = "AWAITING_REPLY"
    CONFIRMED = "CONFIRMED"
    CANCELLED = "CANCELLED"
    MANUAL_CALL = "MANUAL_CALL"


@dataclass
class CartItem:
    """Single item inside an order's shopping cart."""
    product_id: str
    name: str
    quantity: int
    unit_price: float
    is_upsell: bool = False

    @property
    def subtotal(self) -> float:
        return round(self.quantity * self.unit_price, 2)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "product_id": self.product_id,
            "name": self.name,
            "quantity": self.quantity,
            "unit_price": self.unit_price,
            "is_upsell": self.is_upsell,
            "subtotal": self.subtotal,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CartItem":
        return cls(
            product_id=str(data.get("product_id", "ITEM-1")),
            name=str(data.get("name", "منتج")),
            quantity=int(data.get("quantity", 1)),
            unit_price=float(data.get("unit_price", 0.0)),
            is_upsell=bool(data.get("is_upsell", False)),
        )


@dataclass
class OrderModel:
    """Represents a row in the Orders table."""
    store_order_id: str
    customer_phone: str
    cart_items: List[CartItem]
    total_amount: float
    customer_name: str = "عميلنا العزيز"
    shipping_address: str = "غير محدد"
    status: OrderStatus = OrderStatus.PENDING_CONTACT
    platform: str = "custom"
    reminder_sent: bool = False
    id: Optional[int] = None
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    # Risk scoring (empty risk_level == not assessed yet)
    risk_score: int = 0
    risk_level: str = ""  # "" | LOW | MEDIUM | HIGH
    risk_reasons: List[str] = field(default_factory=list)
    initial_risk_score: int = 0
    contact_channel: str = ""  # "" | WHATSAPP | MANUAL_CALL
    risk_updated_at: str = ""

    def recalculate_total(self, shipping_fee: float = 0.0) -> float:
        items_sum = sum(item.subtotal for item in self.cart_items)
        self.total_amount = round(items_sum + shipping_fee, 2)
        return self.total_amount

    def products_summary_arabic(self) -> str:
        if not self.cart_items:
            return "المنتجات المطلوبة"
        return " + ".join(f"{item.name} (عدد {item.quantity})" for item in self.cart_items)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "store_order_id": self.store_order_id,
            "customer_name": self.customer_name,
            "customer_phone": self.customer_phone,
            "shipping_address": self.shipping_address,
            "cart_items": [item.to_dict() for item in self.cart_items],
            "products_summary": self.products_summary_arabic(),
            "total_amount": self.total_amount,
            "status": self.status.value if isinstance(self.status, OrderStatus) else str(self.status),
            "platform": self.platform,
            "reminder_sent": self.reminder_sent,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "risk_score": self.risk_score,
            "risk_level": self.risk_level,
            "risk_reasons": list(self.risk_reasons),
            "initial_risk_score": self.initial_risk_score,
            "contact_channel": self.contact_channel,
            "risk_updated_at": self.risk_updated_at,
        }
