"""
SaaS Pipeline Management, Orders CRM, Knowledge Base RAG, and Worker Sweep Endpoints.
Supports both real-time production sweeps (`simulate_hours=0`) and interactive time-travel simulation
(`?simulate_hours=7` or `?simulate_hours=25`) with detailed diagnostic explanations for the Dashboard.
"""
from datetime import datetime, timedelta, timezone
from typing import Optional
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from app.api.deps import ServiceContainer, get_container
from app.core.exceptions import StorePayloadValidationError
from app.core.logging_config import trace_buffer
from app.models.order import OrderStatus
from app.models.store_knowledge import StoreKnowledgeModel
from app.services.risk.risk_service import CALL_OUTCOMES

router = APIRouter(prefix="/api/v1", tags=["SaaS Pipeline & CRM Management"])


class KnowledgeUpsertRequest(BaseModel):
    topic: str
    content: str
    keywords: list = []
    category: str = "policy"


class StatusOverrideRequest(BaseModel):
    status: str


class CallOutcomeRequest(BaseModel):
    outcome: str  # confirmed | cancelled | no_answer | wrong_number | call_back_later
    notes: str = ""
    updated_address: Optional[str] = None


@router.get("/dashboard/summary")
def get_dashboard_summary(svc: ServiceContainer = Depends(get_container)):
    """Returns comprehensive KPIs, OpenWA engine status, recent orders, and live AI thinking traces."""
    metrics = svc.order_repo.get_metrics_summary()
    orders = [o.to_dict() for o in svc.order_repo.list_orders(limit=50)]
    manual_call_queue = [o.to_dict() for o in svc.order_repo.list_orders(status=OrderStatus.MANUAL_CALL.value, limit=50)]
    knowledge_items = [k.to_dict() for k in svc.knowledge_repo.list_all()]
    traces = trace_buffer.get_recent(limit=40)
    openwa_profile = svc.openwa_session.get_engine_profile_info()

    return {
        "metrics": metrics,
        "openwa_profile": openwa_profile,
        "orders": orders,
        "manual_call_queue": manual_call_queue,
        "knowledge_base": knowledge_items,
        "agent_traces": traces,
    }


@router.get("/orders")
def list_orders(
    status: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    svc: ServiceContainer = Depends(get_container),
):
    return {
        "orders": [o.to_dict() for o in svc.order_repo.list_orders(status=status, limit=limit)]
    }


@router.get("/orders/{order_id}")
def get_order_details(order_id: int, svc: ServiceContainer = Depends(get_container)):
    order = svc.order_repo.get_by_id(order_id)
    chat_history = [m.to_dict() for m in svc.chat_repo.get_history_for_order(order_id)]
    traces = trace_buffer.get_recent(limit=30, order_id=order_id)
    return {
        "order": order.to_dict(),
        "chat_history": chat_history,
        "agent_traces": traces,
    }


@router.patch("/orders/{order_id}/status")
def override_order_status(
    order_id: int,
    body: StatusOverrideRequest,
    svc: ServiceContainer = Depends(get_container),
):
    new_status = OrderStatus(body.status)
    updated = svc.order_repo.update_status(order_id, new_status)
    trace_buffer.record(
        stage="human_approval",
        message=f"Human operator updated order #{updated.store_order_id} status to {new_status.value}",
        order_id=order_id,
    )
    return {"status": "updated", "order": updated.to_dict()}


@router.post("/orders/{order_id}/call-outcome")
def record_call_outcome(
    order_id: int,
    body: CallOutcomeRequest,
    svc: ServiceContainer = Depends(get_container),
):
    """
    The employee reports the result of the manual phone call. The order status is updated
    (confirmed -> CONFIRMED, cancelled / wrong_number -> CANCELLED, no_answer / call_back_later -> stays MANUAL_CALL)
    and the risk score is recalculated so the Dashboard shows the new level.
    """
    if body.outcome not in CALL_OUTCOMES:
        raise StorePayloadValidationError(
            f"Unknown call outcome '{body.outcome}'.", details={"allowed": list(CALL_OUTCOMES.keys())}
        )
    before = svc.order_repo.get_by_id(order_id)
    updated = svc.risk_service.record_call_outcome(
        order_id, body.outcome, notes=body.notes, updated_address=body.updated_address
    )
    return {
        "status": "updated",
        "risk_before": {"score": before.risk_score, "level": before.risk_level},
        "risk_after": {"score": updated.risk_score, "level": updated.risk_level},
        "order": updated.to_dict(),
    }


@router.get("/knowledge")
def list_knowledge(
    category: Optional[str] = Query(default=None),
    svc: ServiceContainer = Depends(get_container),
):
    return {"items": [k.to_dict() for k in svc.knowledge_repo.list_all(category=category)]}


@router.post("/knowledge")
def upsert_knowledge(body: KnowledgeUpsertRequest, svc: ServiceContainer = Depends(get_container)):
    saved = svc.knowledge_repo.upsert(
        StoreKnowledgeModel(
            topic=body.topic,
            content=body.content,
            keywords=[str(k) for k in body.keywords],
            category=body.category,
        )
    )
    return {"status": "saved", "item": saved.to_dict()}


@router.post("/workers/run-anti-ghosting")
def trigger_anti_ghosting_sweep(
    simulate_hours: float = Query(
        default=0.0,
        ge=0.0,
        description="Set to 0 for real production time, or >=6.5 to simulate 6+ hours passing for immediate testing.",
    ),
    svc: ServiceContainer = Depends(get_container),
):
    """
    Triggers the 6-hour Anti-Ghosting reminder sweep.
    Supports `simulate_hours` so developers can test the 6-hour logic immediately without waiting 6 real hours.
    """
    ref_time = datetime.now(timezone.utc) + timedelta(hours=simulate_hours)
    reminded = svc.anti_ghosting_worker.run_sweep(reference_time=ref_time)

    if reminded:
        ids_str = "، ".join(r["store_order_id"] for r in reminded)
        msg = f"✅ تم إرسال رسالة تذكير الـ 6 ساعات لـ {len(reminded)} طلب بنجاح: ({ids_str})"
    else:
        if simulate_hours == 0:
            msg = (
                "ℹ️ فحص الوقت الفعلي: لا توجد طلبات مر عليها 6 ساعات بدون رد من العميل. "
                "(للتجربة الفورية على طلب جديد لم يرد عليه العميل، استخدم زر محاكاة مرور 6 ساعات)."
            )
        else:
            msg = (
                "ℹ️ لم يتم إرسال تذكير: جميع الطلبات إما أن العميل رد عليها بالفعل، أو تم تذكيرها سابقاً، أو أنها مؤكدة/ملغية."
            )

    return {
        "status": "completed",
        "simulated_hours_ahead": simulate_hours,
        "reminded_count": len(reminded),
        "reminded_orders": reminded,
        "message_ar": msg,
    }


@router.post("/workers/run-fallback-escalation")
def trigger_fallback_escalation(
    simulate_hours: float = Query(
        default=0.0,
        ge=0.0,
        description="Set to 0 for real production time, or >=25.0 to simulate 24+ hours passing for immediate testing.",
    ),
    svc: ServiceContainer = Depends(get_container),
):
    """
    Triggers the 24-hour Fallback MANUAL_CALL escalation sweep.
    Supports `simulate_hours` so developers can test the 24-hour escalation immediately without waiting 24 real hours.
    """
    ref_time = datetime.now(timezone.utc) + timedelta(hours=simulate_hours)
    escalated = svc.fallback_worker.run_sweep(reference_time=ref_time)

    if escalated:
        ids_str = "، ".join(e["store_order_id"] for e in escalated)
        msg = f"📞 تم تحويل {len(escalated)} طلب إلى طابور الاتصال اليدوي (MANUAL_CALL): ({ids_str})"
    else:
        if simulate_hours == 0:
            msg = (
                "ℹ️ فحص الوقت الفعلي: لا توجد طلبات مر عليها 24 ساعة بدون رد من العميل. "
                "(للتجربة الفورية على طلب جديد لم يرد عليه العميل، استخدم زر محاكاة مرور 24 ساعة)."
            )
        else:
            msg = (
                "ℹ️ لم يتم تحويل أي طلب لـ MANUAL_CALL: جميع الطلبات إما أن العميل تفاعل معها في الشات، أو أنها مؤكدة/ملغية بالفعل."
            )

    return {
        "status": "completed",
        "simulated_hours_ahead": simulate_hours,
        "escalated_count": len(escalated),
        "escalated_orders": escalated,
        "message_ar": msg,
    }


@router.post("/orders/reset-demo")
def reset_demo_orders(svc: ServiceContainer = Depends(get_container)):
    """Clears all test orders, chat history, and traces so the developer can start with a clean slate without deleting the .db file."""
    with svc.db.get_connection() as conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM Chat_History")
        cur.execute("DELETE FROM Orders")
    trace_buffer.clear()
    trace_buffer.record(stage="system_reset", message="Cleared all demo orders and chat history from dashboard")
    return {"status": "cleared", "message_ar": "🗑️ تم تصفير جميع الطلبات التجريبية وسجل المحادثات بنجاح لبداية نظيفة!"}