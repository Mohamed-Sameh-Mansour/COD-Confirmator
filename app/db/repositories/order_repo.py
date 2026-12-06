"""
Order Repository Module.
Handles CRUD, status transitions, deduplicated cart upsell updates, and accurate financial metrics for the Orders table.
"""
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from app.core.exceptions import OrderNotFoundError
from app.db.session import DatabaseManager, db_manager
from app.models.order import CartItem, OrderModel, OrderStatus


class OrderRepository:
    """Data access layer for the Orders table."""

    def __init__(self, manager: Optional[DatabaseManager] = None):
        self.db = manager or db_manager

    def _row_to_model(self, row: Any) -> OrderModel:
        data = dict(row)
        raw_items = data.get("cart_items", "[]")
        if isinstance(raw_items, str):
            parsed_items = json.loads(raw_items)
        else:
            parsed_items = raw_items
        cart_items = [CartItem.from_dict(item) for item in parsed_items]
        raw_reasons = data.get("risk_reasons") or "[]"
        try:
            risk_reasons = json.loads(raw_reasons) if isinstance(raw_reasons, str) else list(raw_reasons)
        except (ValueError, TypeError):
            risk_reasons = []
        return OrderModel(
            id=int(data["id"]),
            store_order_id=str(data["store_order_id"]),
            customer_name=str(data["customer_name"]),
            customer_phone=str(data["customer_phone"]),
            shipping_address=str(data["shipping_address"]),
            cart_items=cart_items,
            total_amount=float(data["total_amount"]),
            status=OrderStatus(data["status"]),
            platform=str(data.get("platform", "custom")),
            reminder_sent=bool(data.get("reminder_sent", 0)),
            created_at=str(data["created_at"]),
            updated_at=str(data["updated_at"]),
            risk_score=int(data.get("risk_score") or 0),
            risk_level=str(data.get("risk_level") or ""),
            risk_reasons=[str(r) for r in risk_reasons],
            initial_risk_score=int(data.get("initial_risk_score") or 0),
            contact_channel=str(data.get("contact_channel") or ""),
            risk_updated_at=str(data.get("risk_updated_at") or ""),
        )

    def create(self, order: OrderModel) -> OrderModel:
        """Inserts a new order or returns existing order if store_order_id already exists (idempotent)."""
        existing = self.get_by_store_order_id(order.store_order_id)
        if existing is not None:
            return existing

        now = datetime.now(timezone.utc).isoformat()
        order.created_at = order.created_at or now
        order.updated_at = now
        cart_json = json.dumps([item.to_dict() for item in order.cart_items], ensure_ascii=False)
        status_val = order.status.value if isinstance(order.status, OrderStatus) else str(order.status)

        with self.db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO Orders (
                    store_order_id, customer_name, customer_phone, shipping_address,
                    cart_items, total_amount, status, platform, reminder_sent, created_at, updated_at,
                    risk_score, risk_level, risk_reasons, initial_risk_score, contact_channel, risk_updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    order.store_order_id,
                    order.customer_name,
                    order.customer_phone,
                    order.shipping_address,
                    cart_json,
                    order.total_amount,
                    status_val,
                    order.platform,
                    1 if order.reminder_sent else 0,
                    order.created_at,
                    order.updated_at,
                    int(order.risk_score),
                    order.risk_level,
                    json.dumps(list(order.risk_reasons), ensure_ascii=False),
                    int(order.initial_risk_score),
                    order.contact_channel,
                    order.risk_updated_at,
                ),
            )
            order.id = cur.lastrowid
        return order

    def get_by_id(self, order_id: int) -> OrderModel:
        with self.db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT * FROM Orders WHERE id = ?", (order_id,))
            row = cur.fetchone()
            if not row:
                raise OrderNotFoundError(order_id)
            return self._row_to_model(row)

    def get_by_store_order_id(self, store_order_id: str) -> Optional[OrderModel]:
        with self.db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT * FROM Orders WHERE store_order_id = ?", (store_order_id,))
            row = cur.fetchone()
            return self._row_to_model(row) if row else None

    def get_active_order_by_phone(self, customer_phone: str) -> Optional[OrderModel]:
        """Finds the most recent order for a customer phone number."""
        with self.db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT * FROM Orders
                WHERE customer_phone = ?
                ORDER BY CASE WHEN status = 'CANCELLED' THEN 1 ELSE 0 END ASC, id DESC
                LIMIT 1
                """,
                (customer_phone,),
            )
            row = cur.fetchone()
            return self._row_to_model(row) if row else None

    def get_customer_history(self, customer_phone: str, exclude_order_id: Optional[int] = None) -> Dict[str, int]:
        """
        Aggregates a customer's past behaviour (by phone) across all OTHER orders:
        total orders, confirmed, cancelled, and "no reply" (escalated to MANUAL_CALL or reminded without any answer).
        """
        with self.db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT status, reminder_sent FROM Orders
                WHERE customer_phone = ? AND id != ?
                """,
                (customer_phone, exclude_order_id if exclude_order_id is not None else -1),
            )
            rows = cur.fetchall()

        history = {"total_orders": 0, "confirmed": 0, "cancelled": 0, "no_reply": 0}
        for row in rows:
            status = str(row["status"])
            reminded = bool(row["reminder_sent"])
            history["total_orders"] += 1
            if status == OrderStatus.CONFIRMED.value:
                history["confirmed"] += 1
            elif status == OrderStatus.CANCELLED.value:
                history["cancelled"] += 1
            elif status == OrderStatus.MANUAL_CALL.value or (
                reminded and status in (OrderStatus.AWAITING_REPLY.value, OrderStatus.PENDING_CONTACT.value)
            ):
                history["no_reply"] += 1
        return history

    def update_risk(
        self,
        order_id: int,
        risk_score: int,
        risk_level: str,
        risk_reasons: List[str],
        contact_channel: Optional[str] = None,
        set_initial: bool = False,
    ) -> OrderModel:
        """Persists the latest risk score/level/reasons (and optionally the contact channel / initial score)."""
        order = self.get_by_id(order_id)
        now = datetime.now(timezone.utc).isoformat()
        channel = order.contact_channel if contact_channel is None else contact_channel
        initial = int(risk_score) if set_initial else order.initial_risk_score
        reasons_json = json.dumps(list(risk_reasons), ensure_ascii=False)
        with self.db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                UPDATE Orders
                SET risk_score = ?, risk_level = ?, risk_reasons = ?, initial_risk_score = ?,
                    contact_channel = ?, risk_updated_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (int(risk_score), risk_level, reasons_json, initial, channel, now, now, order_id),
            )
        return self.get_by_id(order_id)

    def update_status(self, order_id: int, new_status: OrderStatus, reminder_sent: Optional[bool] = None) -> OrderModel:
        order = self.get_by_id(order_id)
        now = datetime.now(timezone.utc).isoformat()
        rem_val = order.reminder_sent if reminder_sent is None else reminder_sent
        with self.db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                UPDATE Orders
                SET status = ?, reminder_sent = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_status.value, 1 if rem_val else 0, now, order_id),
            )
        return self.get_by_id(order_id)

    def has_upsell_item(self, order_id: int, product_id: Optional[str] = None) -> bool:
        """Checks if an order already has an upsell item (or a specific upsell product_id) in its cart."""
        order = self.get_by_id(order_id)
        for existing in order.cart_items:
            if existing.is_upsell:
                if product_id is None or existing.product_id == product_id:
                    return True
        return False

    def add_upsell_item(self, order_id: int, upsell_item: CartItem) -> OrderModel:
        """
        Appends an upsell item to cart_items and updates total_amount ONLY if that upsell item
        has not already been added to this order (Idempotent Deduplication Guard).
        """
        order = self.get_by_id(order_id)
        # Prevent duplicate upsell additions for the same product_id or any existing upsell
        for existing in order.cart_items:
            if existing.is_upsell and (existing.product_id == upsell_item.product_id or existing.name == upsell_item.name):
                return order

        upsell_item.is_upsell = True
        order.cart_items.append(upsell_item)
        order.total_amount = round(order.total_amount + upsell_item.subtotal, 2)
        now = datetime.now(timezone.utc).isoformat()
        cart_json = json.dumps([item.to_dict() for item in order.cart_items], ensure_ascii=False)

        with self.db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                UPDATE Orders
                SET cart_items = ?, total_amount = ?, updated_at = ?
                WHERE id = ?
                """,
                (cart_json, order.total_amount, now, order_id),
            )
        return self.get_by_id(order_id)

    def update_shipping_address(self, order_id: int, new_address: str) -> OrderModel:
        """Updates the customer's shipping address if corrected during conversation."""
        self.get_by_id(order_id)
        now = datetime.now(timezone.utc).isoformat()
        with self.db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                "UPDATE Orders SET shipping_address = ?, updated_at = ? WHERE id = ?",
                (new_address.strip(), now, order_id),
            )
        return self.get_by_id(order_id)

    def list_orders(self, status: Optional[str] = None, limit: int = 100) -> List[OrderModel]:
        with self.db.get_connection() as conn:
            cur = conn.cursor()
            if status:
                cur.execute("SELECT * FROM Orders WHERE status = ? ORDER BY id DESC LIMIT ?", (status, limit))
            else:
                cur.execute("SELECT * FROM Orders ORDER BY id DESC LIMIT ?", (limit,))
            rows = cur.fetchall()
            return [self._row_to_model(r) for r in rows]

    def get_metrics_summary(self) -> Dict[str, Any]:
        """
        Aggregates order counts and revenue by status for the SaaS Dashboard.
        - `total_pipeline_value`: Sum of active/non-cancelled orders (excludes CANCELLED orders).
        - `confirmed_revenue`: Sum of strictly CONFIRMED orders.
        - `cancelled_value`: Sum of CANCELLED orders.
        - `upsell_orders_count`: Count of non-cancelled orders containing an upsell item.
        """
        orders = self.list_orders(limit=10000)
        counts = {s.value: 0 for s in OrderStatus}
        active_pipeline_revenue = 0.0
        confirmed_revenue = 0.0
        cancelled_revenue = 0.0
        upsell_count = 0
        risk_breakdown = {"LOW": 0, "MEDIUM": 0, "HIGH": 0, "UNASSESSED": 0}
        assessed_scores: List[int] = []

        for o in orders:
            if o.risk_level in ("LOW", "MEDIUM", "HIGH"):
                risk_breakdown[o.risk_level] += 1
                assessed_scores.append(o.risk_score)
            else:
                risk_breakdown["UNASSESSED"] += 1
            st = o.status.value if isinstance(o.status, OrderStatus) else str(o.status)
            counts[st] = counts.get(st, 0) + 1

            if st == OrderStatus.CANCELLED.value:
                cancelled_revenue += o.total_amount
            else:
                active_pipeline_revenue += o.total_amount
                if any(item.is_upsell for item in o.cart_items):
                    upsell_count += 1

            if st == OrderStatus.CONFIRMED.value:
                confirmed_revenue += o.total_amount

        return {
            "total_orders": len(orders),
            "active_orders_count": len(orders) - counts.get(OrderStatus.CANCELLED.value, 0),
            "status_breakdown": counts,
            "total_pipeline_value": round(active_pipeline_revenue, 2),
            "confirmed_revenue": round(confirmed_revenue, 2),
            "cancelled_value": round(cancelled_revenue, 2),
            "upsell_orders_count": upsell_count,
            "risk_breakdown": risk_breakdown,
            "avg_risk_score": round(sum(assessed_scores) / len(assessed_scores), 1) if assessed_scores else 0.0,
            "confirmation_rate_percent": round((counts[OrderStatus.CONFIRMED.value] / len(orders)) * 100, 1) if orders else 0.0,
        }