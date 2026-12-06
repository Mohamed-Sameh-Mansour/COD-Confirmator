"""
OpenWA Incoming Webhook Endpoint (Section 4 Stage 2 & Stage 3 of PDF Specification).
Route:
- `POST /api/whatsapp/incoming`
Handles:
1. HMAC-SHA256 webhook signature verification from OpenWA Gateway
2. Filtering out group messages (`isGroup`) and self-sent messages (`fromMe`)
3. Voice Note (PTT/Audio) detection -> downloading via `OpenWAMediaHandler` -> Egyptian Arabic STT via `GroqWhisperSTTService`
4. Passing text or transcribed voice note to `HybridAIAgentExecutor` (Gemini 2.5 Flash / Groq Llama-3.3 + RAG + Tools)
5. Sending the AI Agent's Egyptian Arabic reply back to the customer via `OpenWAClient`
"""
import json
from typing import Optional
from fastapi import APIRouter, Depends, Header, Request
from app.api.deps import ServiceContainer, get_container
from app.core.exceptions import OrderNotFoundError, StorePayloadValidationError
from app.core.security import verify_openwa_signature

router = APIRouter(prefix="/api/whatsapp", tags=["OpenWA Incoming Webhooks"])


@router.post("/incoming")
async def receive_openwa_webhook(
    request: Request,
    x_openwa_signature: Optional[str] = Header(default=None),
    x_hub_signature_256: Optional[str] = Header(default=None),
    svc: ServiceContainer = Depends(get_container),
):
    raw_body = await request.body()
    sig_header = x_openwa_signature or x_hub_signature_256
    verify_openwa_signature(
        raw_body,
        sig_header,
        svc.cfg.OPENWA_WEBHOOK_SECRET,
        dev_mode_skip=svc.cfg.DEV_MODE_SKIP_SIGNATURE,
    )

    try:
        envelope = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    except Exception as exc:
        raise StorePayloadValidationError(f"Invalid OpenWA webhook JSON: {exc}") from exc

    event_name = envelope.get("event", "message.received")
    data = envelope.get("data") if isinstance(envelope.get("data"), dict) else envelope

    # Ignore non-message events, outbound messages (fromMe), or group messages (isGroup)
    if event_name not in ("message.received", "message", "onMessage"):
        return {"status": "ignored", "reason": f"Non-message event '{event_name}'"}
    if data.get("fromMe") is True or data.get("isGroup") is True:
        return {"status": "ignored", "reason": "Ignored self or group message"}

    ext_id = data.get("id")
    if ext_id and svc.chat_repo.has_external_message_id(str(ext_id)):
        return {"status": "ignored", "reason": "Duplicate external_message_id already processed"}

    raw_sender = data.get("chatId") or data.get("sender") or data.get("from")
    if not raw_sender:
        raise StorePayloadValidationError("OpenWA webhook missing 'chatId' or 'sender'.")

    customer_phone = svc.openwa_client.resolve_customer_phone(str(raw_sender))  # handles @c.us and privacy @lid ids
    order = svc.order_repo.get_active_order_by_phone(customer_phone)
    if order is None:
        raise OrderNotFoundError(customer_phone)

    # Check if incoming message is a Voice Note (PTT / Audio) or Text
    media_type = "text"
    if svc.openwa_media.is_voice_message(data):
        media_type = "audio"
        audio_bytes, filename = svc.openwa_media.extract_audio_bytes(data)
        customer_text = svc.groq_stt.transcribe_voice_note(
            audio_bytes=audio_bytes,
            filename=filename,
            order_id=order.id,
            simulated_text=data.get("simulatedTranscript"),
        )
    else:
        customer_text = str(data.get("body") or data.get("text") or "").strip()
        if not customer_text:
            raise StorePayloadValidationError("Incoming text message body is empty.")

    # Execute AI Agent turn (RAG + Gemini/Groq + Tool Calls)
    status_before_turn = order.status
    agent_result = svc.agent_executor.process_customer_turn(
        order_id=order.id,
        customer_text=customer_text,
        media_type=media_type,
        external_message_id=data.get("id"),
    )

    # Re-score the order after the WhatsApp conversation (confirmed / cancelled / still undecided)
    risk_update = svc.risk_service.reassess_after_whatsapp(order.id, previous_status=status_before_turn)
    agent_result["risk_update"] = risk_update
    agent_result["order_status"] = svc.order_repo.get_by_id(order.id).status.value

    # Dispatch reply back to customer over OpenWA
    wa_send_result = svc.openwa_client.send_text_message(
        phone_or_chat_id=order.customer_phone,
        text=agent_result["reply_text"],
        order_id=order.id,
    )

    return {
        "status": "processed",
        "media_type": media_type,
        "transcribed_or_input_text": customer_text,
        "agent_result": agent_result,
        "openwa_outbound": wa_send_result,
    }
