"""
Agent Tools Execution Module (Section 4 Stage 3 & Section 5 of PDF Specification).
Implements strict state-machine guards and deduplication:
- `confirm_order(order_id, updated_address=None, allow_reactivate=False)` -> Changes status to CONFIRMED (blocks accidental confirmation of CANCELLED orders unless reactivation is explicitly requested)
- `cancel_order(order_id, reason="")` -> Changes status to CANCELLED
- `upsell_product(order_id, product_id, product_name, unit_price, quantity=1)` -> Deduplicated: adds upsell ONCE per order and refuses on CANCELLED orders
"""
from typing import Any, Dict, Optional
from app.core.logging_config import trace_buffer
from app.db.repositories.order_repo import OrderRepository
from app.models.order import CartItem, OrderModel, OrderStatus


class AgentToolkit:
    """Executes the three official AI Agent tools against the database with strict state and deduplication guards."""

    def __init__(self, order_repo: Optional[OrderRepository] = None):
        self.order_repo = order_repo or OrderRepository()

    def confirm_order(
        self,
        order_id: int,
        updated_address: Optional[str] = None,
        allow_reactivate: bool = False,
    ) -> Dict[str, Any]:
        """Tool 1: Finalizes the order and transitions its status to CONFIRMED."""
        current_order = self.order_repo.get_by_id(order_id)

        # State Guard: Do not silently confirm a CANCELLED order unless customer explicitly asked to reactivate
        if current_order.status == OrderStatus.CANCELLED and not allow_reactivate:
            trace_buffer.record(
                stage="tool_guard_blocked",
                message=f"Blocked confirm_order() because order #{current_order.store_order_id} is CANCELLED (requires explicit reactivation)",
                order_id=order_id,
                tool_name="confirm_order",
                status="blocked",
            )
            return {
                "tool": "confirm_order",
                "status": "blocked_cancelled",
                "order_status": current_order.status.value,
                "shipping_address": current_order.shipping_address,
                "total_amount": current_order.total_amount,
                "message": "الطلب ملغي حالياً ولا يمكن تأكيده بدون طلب إعادة تفعيل صريح.",
            }

        address_changed = False
        if updated_address and updated_address.strip() and updated_address.strip() != current_order.shipping_address:
            self.order_repo.update_shipping_address(order_id, updated_address.strip())
            address_changed = True

        already_confirmed = current_order.status == OrderStatus.CONFIRMED and not address_changed
        updated_order: OrderModel = self.order_repo.update_status(order_id, OrderStatus.CONFIRMED)

        trace_buffer.record(
            stage="tool_call",
            message=(
                f"Order #{updated_order.store_order_id} already CONFIRMED (no duplicate action)"
                if already_confirmed
                else f"Executed confirm_order() -> Status changed to CONFIRMED (Total: {updated_order.total_amount} EGP)"
            ),
            order_id=order_id,
            tool_name="confirm_order",
            metadata={
                "updated_address": updated_address,
                "already_confirmed": already_confirmed,
                "reactivated": allow_reactivate,
                "total_amount": updated_order.total_amount,
            },
        )
        return {
            "tool": "confirm_order",
            "status": "already_confirmed" if already_confirmed else "success",
            "order_status": updated_order.status.value,
            "shipping_address": updated_order.shipping_address,
            "total_amount": updated_order.total_amount,
        }

    def cancel_order(self, order_id: int, reason: str = "تراجع العميل عن الشراء") -> Dict[str, Any]:
        """Tool 2: Cancels the order when the customer declines or withdraws."""
        current_order = self.order_repo.get_by_id(order_id)
        already_cancelled = current_order.status == OrderStatus.CANCELLED
        updated_order: OrderModel = self.order_repo.update_status(order_id, OrderStatus.CANCELLED)

        trace_buffer.record(
            stage="tool_call",
            message=(
                f"Order #{updated_order.store_order_id} is already CANCELLED"
                if already_cancelled
                else f"Executed cancel_order() -> Status changed to CANCELLED (Reason: {reason})"
            ),
            order_id=order_id,
            tool_name="cancel_order",
            metadata={"reason": reason, "already_cancelled": already_cancelled},
        )
        return {
            "tool": "cancel_order",
            "status": "already_cancelled" if already_cancelled else "success",
            "order_status": updated_order.status.value,
            "reason": reason,
        }

    def upsell_product(
        self,
        order_id: int,
        product_id: str = "UPSELL-199",
        product_name: str = "عرض الإضافة الذكية بخصم 50%",
        unit_price: float = 199.0,
        quantity: int = 1,
    ) -> Dict[str, Any]:
        """
        Tool 3: Adds the upsell product to the order's cart_items and updates total_amount.
        Enforces:
        1. Cannot add upsell to a CANCELLED order.
        2. Cannot add the same upsell more than once (Deduplication Guard).
        """
        current_order = self.order_repo.get_by_id(order_id)

        # Guard 1: Block upsell on CANCELLED orders
        if current_order.status == OrderStatus.CANCELLED:
            trace_buffer.record(
                stage="tool_guard_blocked",
                message=f"Blocked upsell_product() because order #{current_order.store_order_id} is CANCELLED",
                order_id=order_id,
                tool_name="upsell_product",
                status="blocked",
            )
            return {
                "tool": "upsell_product",
                "status": "blocked_cancelled",
                "order_status": current_order.status.value,
                "new_total_amount": current_order.total_amount,
                "message": "لا يمكن إضافة عرض إضافي لطلب ملغي.",
            }

        # Guard 2: Prevent duplicate upsell additions on the same order
        if self.order_repo.has_upsell_item(order_id, product_id=product_id) or self.order_repo.has_upsell_item(order_id):
            trace_buffer.record(
                stage="tool_guard_deduplicated",
                message=f"Skipped duplicate upsell_product() on order #{current_order.store_order_id} (Total stays {current_order.total_amount} EGP)",
                order_id=order_id,
                tool_name="upsell_product",
                status="deduplicated",
            )
            return {
                "tool": "upsell_product",
                "status": "already_added",
                "order_status": current_order.status.value,
                "new_total_amount": current_order.total_amount,
                "message": "العرض الإضافي مسجل ومضاف لطلبك بالفعل مرة واحدة.",
            }

        item = CartItem(
            product_id=product_id,
            name=product_name,
            quantity=max(1, int(quantity)),
            unit_price=float(unit_price),
            is_upsell=True,
        )
        updated_order = self.order_repo.add_upsell_item(order_id, item)
        if updated_order.status != OrderStatus.CONFIRMED:
            updated_order = self.order_repo.update_status(order_id, OrderStatus.CONFIRMED)

        trace_buffer.record(
            stage="tool_call",
            message=f"Executed upsell_product('{product_name}', +{item.subtotal} EGP) -> New Total: {updated_order.total_amount} EGP",
            order_id=order_id,
            tool_name="upsell_product",
            metadata={"added_item": item.to_dict(), "new_total": updated_order.total_amount},
        )
        return {
            "tool": "upsell_product",
            "status": "success",
            "order_status": updated_order.status.value,
            "added_item": item.to_dict(),
            "new_total_amount": updated_order.total_amount,
        }