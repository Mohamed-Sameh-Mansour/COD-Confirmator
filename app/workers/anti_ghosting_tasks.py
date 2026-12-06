"""
Anti-Ghosting Task Worker (Section 5 of PDF Specification).
Monitors open orders (`PENDING_CONTACT` / `AWAITING_REPLY`) where the customer has not replied
within 6 hours (`ANTI_GHOSTING_HOURS`), and sends exactly ONE reminder message (`reminder_sent = True`).
"""
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from app.core.config import Settings, settings
from app.core.logging_config import trace_buffer
from app.db.repositories.chat_repo import ChatRepository
from app.db.repositories.order_repo import OrderRepository
from app.models.chat_history import SenderType
from app.models.order import OrderStatus
from app.services.openwa.client import OpenWAClient


class AntiGhostingWorker:
    """Sweeps silent orders older than 6 hours and sends a single gentle follow-up reminder."""

    def __init__(
        self,
        config: Optional[Settings] = None,
        order_repo: Optional[OrderRepository] = None,
        chat_repo: Optional[ChatRepository] = None,
        openwa_client: Optional[OpenWAClient] = None,
    ):
        self.cfg = config or settings
        self.order_repo = order_repo or OrderRepository()
        self.chat_repo = chat_repo or ChatRepository()
        self.openwa_client = openwa_client or OpenWAClient(config=self.cfg)

    def run_sweep(self, reference_time: Optional[datetime] = None) -> List[Dict[str, Any]]:
        """
        Finds all orders in `PENDING_CONTACT` or `AWAITING_REPLY` with `reminder_sent == False`,
        zero customer replies, and `created_at` older than `ANTI_GHOSTING_HOURS` (6 hours).
        """
        now = reference_time or datetime.now(timezone.utc)
        threshold = now - timedelta(hours=self.cfg.ANTI_GHOSTING_HOURS)
        reminded: List[Dict[str, Any]] = []

        candidates = self.order_repo.list_orders(limit=500)
        for order in candidates:
            if order.status not in (OrderStatus.PENDING_CONTACT, OrderStatus.AWAITING_REPLY):
                continue
            if order.reminder_sent:
                continue

            created_dt = datetime.fromisoformat(order.created_at)
            if created_dt.tzinfo is None:
                created_dt = created_dt.replace(tzinfo=timezone.utc)

            if created_dt <= threshold and self.chat_repo.count_user_replies(order.id) == 0:
                reminder_text = self.openwa_client.build_anti_ghosting_reminder(order)
                wa_resp = self.openwa_client.send_text_message(
                    phone_or_chat_id=order.customer_phone,
                    text=reminder_text,
                    order_id=order.id,
                )
                self.chat_repo.add_message(
                    order_id=order.id,
                    sender_type=SenderType.BOT,
                    message_text=reminder_text,
                    media_type="text",
                    external_message_id=wa_resp.get("messageId"),
                )
                updated = self.order_repo.update_status(
                    order.id, OrderStatus.AWAITING_REPLY, reminder_sent=True
                )
                trace_buffer.record(
                    stage="anti_ghosting",
                    message=f"Sent 6-hour anti-ghosting reminder to order #{order.store_order_id}",
                    order_id=order.id,
                )
                reminded.append(
                    {
                        "order_id": updated.id,
                        "store_order_id": updated.store_order_id,
                        "reminder_sent": updated.reminder_sent,
                        "reminder_text": reminder_text,
                    }
                )
        return reminded
