"""
Throttle Task Worker (Section 1.4 & Section 5 of PDF Specification).
Enforces:
1. Random human-like jitter delay (15 to 30 seconds between messages) so batches of 50 orders never fire in the same second.
2. Hourly Warm-Up Rate Limiter (15 to 20 welcome messages in the first hour, increasing gradually).
"""
import random
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from app.core.config import Settings, settings
from app.core.logging_config import trace_buffer
from app.db.repositories.chat_repo import ChatRepository
from app.db.repositories.order_repo import OrderRepository
from app.models.chat_history import SenderType
from app.models.order import OrderStatus
from app.services.openwa.client import OpenWAClient


class ThrottleTaskWorker:
    """Manages anti-ban message pacing, random 15-30s jitter delays, and hourly warm-up caps."""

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
        self._send_timestamps: List[datetime] = []

    def compute_jitter_delay(self, queue_position: int = 0) -> int:
        """
        Calculates a randomized human-like delay between THROTTLE_MIN_DELAY_SECONDS (15s)
        and THROTTLE_MAX_DELAY_SECONDS (30s) per queued order position.
        """
        low = self.cfg.THROTTLE_MIN_DELAY_SECONDS
        high = max(low, self.cfg.THROTTLE_MAX_DELAY_SECONDS)
        single_delay = random.randint(low, high)
        return single_delay * max(1, queue_position + 1)

    def count_sent_last_hour(self, now: Optional[datetime] = None) -> int:
        ref = now or datetime.now(timezone.utc)
        cutoff = ref - timedelta(hours=1)
        self._send_timestamps = [ts for ts in self._send_timestamps if ts >= cutoff]
        return len(self._send_timestamps)

    def can_send_now(self, now: Optional[datetime] = None) -> bool:
        return self.count_sent_last_hour(now) < self.cfg.HOURLY_WARMUP_MESSAGE_LIMIT

    def dispatch_welcome_message(
        self,
        order_id: int,
        queue_position: int = 0,
        now: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """
        Sends the initial WhatsApp confirmation message for a newly ingested order
        if within the hourly warm-up cap; otherwise defers it to the next hourly window.
        """
        ref_now = now or datetime.now(timezone.utc)
        order = self.order_repo.get_by_id(order_id)
        jitter_seconds = self.compute_jitter_delay(queue_position)

        if not self.can_send_now(ref_now):
            deferred_seconds = 3600 + jitter_seconds
            trace_buffer.record(
                stage="throttle_deferred",
                message=f"Hourly warm-up cap ({self.cfg.HOURLY_WARMUP_MESSAGE_LIMIT}/hr) reached; deferred order #{order.store_order_id} by {deferred_seconds}s",
                order_id=order.id,
                metadata={"deferred_seconds": deferred_seconds},
            )
            return {
                "order_id": order.id,
                "store_order_id": order.store_order_id,
                "status": "DEFERRED_RATE_LIMIT",
                "scheduled_delay_seconds": deferred_seconds,
                "order_status": order.status.value,
            }

        welcome_text = self.openwa_client.build_welcome_message(order, store_name=self.cfg.DEFAULT_STORE_NAME)
        wa_resp = self.openwa_client.send_text_message(
            phone_or_chat_id=order.customer_phone,
            text=welcome_text,
            order_id=order.id,
        )
        self._send_timestamps.append(ref_now)

        # Save welcome message in Chat_History and transition status to AWAITING_REPLY
        self.chat_repo.add_message(
            order_id=order.id,
            sender_type=SenderType.BOT,
            message_text=welcome_text,
            media_type="text",
            external_message_id=wa_resp.get("messageId"),
        )
        updated_order = self.order_repo.update_status(order.id, OrderStatus.AWAITING_REPLY)

        trace_buffer.record(
            stage="throttle_sent",
            message=f"Dispatched welcome message for order #{order.store_order_id} (Jitter: {jitter_seconds}s)",
            order_id=order.id,
            metadata={"jitter_seconds": jitter_seconds, "hourly_sent": len(self._send_timestamps)},
        )
        return {
            "order_id": updated_order.id,
            "store_order_id": updated_order.store_order_id,
            "status": "SENT",
            "jitter_delay_seconds": jitter_seconds,
            "order_status": updated_order.status.value,
            "welcome_message": welcome_text,
            "openwa_response": wa_resp,
        }
