"""
Risk Service (orchestration layer).

Flow implemented here:
1. `process_new_order()`        -> compute risk for a NEW order, then route it:
                                    HIGH  -> status MANUAL_CALL (employee calls manually, no WhatsApp message is sent)
                                    LOW / MEDIUM -> WhatsApp welcome message (existing ThrottleTaskWorker)
2. `record_call_outcome()`      -> employee talked to the customer: recompute risk, update status & dashboard.
3. `reassess_after_whatsapp()`  -> after each AI-agent turn: recompute risk according to what the conversation
                                    produced (confirmed / cancelled / customer replied but still undecided).
4. `record_no_response()`       -> customer ignored WhatsApp until the fallback window: bump risk.
"""
from typing import Any, Dict, Optional
from app.core.config import Settings, settings
from app.core.logging_config import trace_buffer
from app.db.repositories.chat_repo import ChatRepository
from app.db.repositories.order_repo import OrderRepository
from app.models.chat_history import SenderType
from app.models.order import OrderModel, OrderStatus
from app.services.risk.risk_engine import (
    CHANNEL_MANUAL_CALL,
    CHANNEL_WHATSAPP,
    EVENT_DELTAS,
    RiskAssessment,
    RiskEngine,
    score_address_quality,
)
from app.workers.throttle_tasks import ThrottleTaskWorker

# Call outcome (entered by the employee on the dashboard) -> (risk event, resulting order status or None = unchanged)
CALL_OUTCOMES: Dict[str, Dict[str, Any]] = {
    "confirmed": {"event": "call_confirmed", "status": OrderStatus.CONFIRMED},
    "cancelled": {"event": "cancelled", "status": OrderStatus.CANCELLED},
    "no_answer": {"event": "no_answer", "status": None},
    "wrong_number": {"event": "wrong_number", "status": OrderStatus.CANCELLED},
    "call_back_later": {"event": "call_back_later", "status": None},
}


class RiskService:
    """Connects the RiskEngine with orders, chat history, the WhatsApp throttle worker and the dashboard data."""

    def __init__(
        self,
        config: Optional[Settings] = None,
        order_repo: Optional[OrderRepository] = None,
        chat_repo: Optional[ChatRepository] = None,
        throttle_worker: Optional[ThrottleTaskWorker] = None,
        engine: Optional[RiskEngine] = None,
    ):
        self.cfg = config or settings
        self.order_repo = order_repo or OrderRepository()
        self.chat_repo = chat_repo or ChatRepository()
        self.throttle_worker = throttle_worker or ThrottleTaskWorker(
            config=self.cfg, order_repo=self.order_repo, chat_repo=self.chat_repo
        )
        self.engine = engine or RiskEngine(
            medium_threshold=self.cfg.RISK_MEDIUM_THRESHOLD,
            high_threshold=self.cfg.RISK_HIGH_THRESHOLD,
        )

    # ------------------------------------------------------------------ helpers
    def _save(self, order: OrderModel, assessment: RiskAssessment, channel: Optional[str] = None, initial: bool = False) -> OrderModel:
        return self.order_repo.update_risk(
            order.id,
            risk_score=assessment.score,
            risk_level=assessment.level,
            risk_reasons=assessment.reasons,
            contact_channel=channel,
            set_initial=initial,
        )

    def _trace(self, order: OrderModel, message: str, stage: str = "risk_scoring", **metadata: Any) -> None:
        trace_buffer.record(stage=stage, message=message, order_id=order.id, metadata=metadata)

    # ------------------------------------------------------------------ 1) new order
    def assess_order(self, order: OrderModel) -> RiskAssessment:
        history = self.order_repo.get_customer_history(order.customer_phone, exclude_order_id=order.id)
        return self.engine.assess_new_order(
            customer_name=order.customer_name,
            customer_phone=order.customer_phone,
            shipping_address=order.shipping_address,
            history=history,
        )

    def process_new_order(self, order_id: int, queue_position: int = 0) -> Dict[str, Any]:
        """Scores the new order and sends it to the right channel. Returns a dict shaped like the old dispatch result."""
        order = self.order_repo.get_by_id(order_id)

        # Idempotency: a duplicated webhook must not re-score / re-message an order that was already routed.
        if order.risk_level and order.contact_channel:
            return {
                "order_id": order.id,
                "store_order_id": order.store_order_id,
                "status": "SKIPPED_ALREADY_ROUTED",
                "order_status": order.status.value,
                "risk_score": order.risk_score,
                "risk_level": order.risk_level,
                "contact_channel": order.contact_channel,
            }

        assessment = self.assess_order(order)
        channel = assessment.recommended_channel
        order = self._save(order, assessment, channel=channel, initial=True)
        self._trace(
            order,
            f"Order #{order.store_order_id} risk = {assessment.score}/100 ({assessment.level}) -> {channel}",
            risk_score=assessment.score,
            risk_level=assessment.level,
            channel=channel,
        )

        if channel == CHANNEL_MANUAL_CALL:
            self.order_repo.update_status(order.id, OrderStatus.MANUAL_CALL)
            self.chat_repo.add_message(
                order_id=order.id,
                sender_type=SenderType.SYSTEM,
                message_text=(
                    f"🔴 ريسك عالي ({assessment.score}/100) - تم تحويل الطلب للاتصال اليدوي مباشرة. الأسباب: "
                    + "، ".join(assessment.reasons)
                ),
                media_type="text",
            )
            refreshed = self.order_repo.get_by_id(order.id)
            return {
                "order_id": refreshed.id,
                "store_order_id": refreshed.store_order_id,
                "status": "ROUTED_MANUAL_CALL",
                "order_status": refreshed.status.value,
                "risk_score": refreshed.risk_score,
                "risk_level": refreshed.risk_level,
                "contact_channel": refreshed.contact_channel,
            }

        dispatch = self.throttle_worker.dispatch_welcome_message(order.id, queue_position=queue_position)
        dispatch.update(
            {
                "risk_score": assessment.score,
                "risk_level": assessment.level,
                "contact_channel": channel,
            }
        )
        return dispatch

    # ------------------------------------------------------------------ 2) after manual call
    def record_call_outcome(
        self,
        order_id: int,
        outcome: str,
        notes: str = "",
        updated_address: Optional[str] = None,
    ) -> OrderModel:
        """Employee finished (or failed) a phone call: update status + recompute risk for the dashboard."""
        if outcome not in CALL_OUTCOMES:
            raise ValueError(f"Unknown call outcome '{outcome}'. Allowed: {', '.join(CALL_OUTCOMES)}")
        rule = CALL_OUTCOMES[outcome]
        order = self.order_repo.get_by_id(order_id)

        extra_delta = 0
        extra_reason = None
        if updated_address and updated_address.strip() and updated_address.strip() != order.shipping_address:
            old_q = score_address_quality(order.shipping_address)
            self.order_repo.update_shipping_address(order_id, updated_address.strip())
            new_q = score_address_quality(updated_address)
            # new address quality changes the risk the same way it was originally scored (35 points at most)
            extra_delta = round((old_q - new_q) / 100 * 35) + EVENT_DELTAS["address_verified"]
            extra_reason = f"تم تصحيح العنوان مع العميل - جودة {old_q}→{new_q} ({extra_delta:+d})"
            order = self.order_repo.get_by_id(order_id)

        assessment = self.engine.apply_event(
            order.risk_score, rule["event"], order.risk_reasons, extra_delta=extra_delta, extra_reason=extra_reason
        )
        if notes.strip():
            assessment.reasons.append(f"ملاحظة الموظف: {notes.strip()}")
            assessment.reasons = assessment.reasons[-12:]

        self._save(order, assessment, channel=CHANNEL_MANUAL_CALL)
        if rule["status"] is not None:
            self.order_repo.update_status(order_id, rule["status"])
        updated = self.order_repo.get_by_id(order_id)

        self.chat_repo.add_message(
            order_id=order_id,
            sender_type=SenderType.SYSTEM,
            message_text=(
                f"📞 نتيجة المكالمة: {outcome} | الريسك {order.risk_score} → {updated.risk_score} ({updated.risk_level})"
                + (f" | {notes.strip()}" if notes.strip() else "")
            ),
            media_type="text",
        )
        self._trace(
            updated,
            f"Call outcome '{outcome}' for #{updated.store_order_id}: risk {order.risk_score} -> {updated.risk_score} ({updated.risk_level}), status {updated.status.value}",
            stage="risk_after_call",
            outcome=outcome,
        )
        return updated

    # ------------------------------------------------------------------ 3) after WhatsApp conversation turn
    def reassess_after_whatsapp(self, order_id: int, previous_status: OrderStatus) -> Dict[str, Any]:
        """
        Called after each AI-agent turn. Looks at what the conversation produced:
        - became CONFIRMED  -> risk drops
        - became CANCELLED  -> risk rises
        - still undecided   -> small drop on the customer's first reply (he is at least responsive)
        """
        order = self.order_repo.get_by_id(order_id)
        result: Dict[str, Any] = {
            "order_id": order.id,
            "risk_score": order.risk_score,
            "risk_level": order.risk_level,
            "event": None,
        }
        if not order.risk_level:  # order predates the risk feature
            return result

        event: Optional[str] = None
        if order.status == OrderStatus.CONFIRMED and previous_status != OrderStatus.CONFIRMED:
            event = "whatsapp_confirmed"
        elif order.status == OrderStatus.CANCELLED and previous_status != OrderStatus.CANCELLED:
            event = "cancelled"
        elif order.status not in (OrderStatus.CONFIRMED, OrderStatus.CANCELLED) and self.chat_repo.count_user_replies(order.id) == 1:
            event = "customer_replied"

        if event is None:
            return result

        assessment = self.engine.apply_event(order.risk_score, event, order.risk_reasons)
        order = self._save(order, assessment)
        result.update(event=event, risk_score=order.risk_score, risk_level=order.risk_level)
        self._trace(
            order,
            f"WhatsApp outcome '{event}' for #{order.store_order_id}: risk -> {order.risk_score} ({order.risk_level})",
            stage="risk_after_whatsapp",
            event=event,
        )

        return result

    # ------------------------------------------------------------------ 4) no response (called by FallbackManualCallWorker)
    def record_no_response(self, order_id: int) -> OrderModel:
        """Customer ignored WhatsApp (and the reminder) until the fallback window: risk goes up, order goes to calls."""
        order = self.order_repo.get_by_id(order_id)
        if not order.risk_level:
            return order
        assessment = self.engine.apply_event(order.risk_score, "no_answer", order.risk_reasons)
        updated = self._save(order, assessment, channel=CHANNEL_MANUAL_CALL)
        self._trace(
            updated,
            f"No WhatsApp response for #{updated.store_order_id}: risk {order.risk_score} -> {updated.risk_score} ({updated.risk_level})",
            stage="risk_no_response",
        )
        return updated
