"""
Fallback Task Worker (Section 5 of PDF Specification).
If a customer still has not replied 24 hours (`FALLBACK_MANUAL_CALL_HOURS`) after order creation
(and after receiving the reminder), transitions the order status to `MANUAL_CALL`
so customer service agents can call them by phone instead of cancelling by mistake.
"""
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from app.core.config import Settings, settings
from app.core.logging_config import trace_buffer
from app.db.repositories.chat_repo import ChatRepository
from app.db.repositories.order_repo import OrderRepository
from app.models.chat_history import SenderType
from app.models.order import OrderStatus


class FallbackManualCallWorker:
    """Escalates unresponsive orders (>24 hours) to `MANUAL_CALL` for human phone follow-up."""

    def __init__(
        self,
        config: Optional[Settings] = None,
        order_repo: Optional[OrderRepository] = None,
        chat_repo: Optional[ChatRepository] = None,
        risk_service: Optional[Any] = None,
    ):
        self.cfg = config or settings
        self.order_repo = order_repo or OrderRepository()
        self.chat_repo = chat_repo or ChatRepository()
        self.risk_service = risk_service  # optional: bumps the order's risk when the customer never replied

    def run_sweep(self, reference_time: Optional[datetime] = None) -> List[Dict[str, Any]]:
        now = reference_time or datetime.now(timezone.utc)
        threshold = now - timedelta(hours=self.cfg.FALLBACK_MANUAL_CALL_HOURS)
        escalated: List[Dict[str, Any]] = []

        candidates = self.order_repo.list_orders(limit=500)
        for order in candidates:
            if order.status not in (OrderStatus.PENDING_CONTACT, OrderStatus.AWAITING_REPLY):
                continue

            created_dt = datetime.fromisoformat(order.created_at)
            if created_dt.tzinfo is None:
                created_dt = created_dt.replace(tzinfo=timezone.utc)

            if created_dt <= threshold and self.chat_repo.count_user_replies(order.id) == 0:
                updated = self.order_repo.update_status(order.id, OrderStatus.MANUAL_CALL)
                if self.risk_service is not None:
                    updated = self.risk_service.record_no_response(order.id)
                self.chat_repo.add_message(
                    order_id=order.id,
                    sender_type=SenderType.SYSTEM,
                    message_text="تم تحويل الطلب إلى MANUAL_CALL بعد مرور 24 ساعة بدون رد ليتصل به موظف خدمة العملاء هاتفياً.",
                    media_type="text",
                )
                trace_buffer.record(
                    stage="fallback_manual_call",
                    message=f"Escalated order #{order.store_order_id} to MANUAL_CALL after 24h timeout",
                    order_id=order.id,
                )
                escalated.append(
                    {
                        "order_id": updated.id,
                        "store_order_id": updated.store_order_id,
                        "customer_name": updated.customer_name,
                        "customer_phone": updated.customer_phone,
                        "status": updated.status.value,
                    }
                )
        return escalated
