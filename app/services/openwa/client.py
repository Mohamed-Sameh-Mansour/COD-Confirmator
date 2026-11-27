"""
OpenWA Gateway REST API Client (https://github.com/rmyndharis/OpenWA & https://docs.open-wa.org/api-reference).
Supports:
- Sending text messages via `POST /api/sessions/{sessionId}/messages/send-text`
- Sending welcome confirmation templates in Egyptian Arabic
- Supporting both `whatsapp-web.js` and `baileys` engines (Choice 1C)
- Built-in Mock/Simulation mode when OpenWA container is not running locally
"""
from typing import Any, Dict, List, Optional
import httpx
from app.core.config import Settings, settings
from app.core.exceptions import OpenWAGatewayError
from app.core.logging_config import get_logger, trace_buffer
from app.core.security import format_openwa_chat_id
from app.models.order import OrderModel

logger = get_logger("app.services.openwa.client")


class OpenWAClient:
    """HTTP Client for interacting with the self-hosted OpenWA Gateway on port 2785."""

    def __init__(self, config: Optional[Settings] = None, transport: Optional[httpx.BaseTransport] = None):
        self.cfg = config or settings
        self.base_url = self.cfg.OPENWA_BASE_URL.rstrip("/")
        self.session_id = self.cfg.OPENWA_SESSION_ID
        self.transport = transport
        self.sent_messages_log: List[Dict[str, Any]] = []

    def _headers(self) -> Dict[str, str]:
        return {
            "Content-Type": "application/json",
            "X-API-Key": self.cfg.OPENWA_API_KEY,
        }

    @staticmethod
    def build_welcome_message(order: OrderModel, store_name: Optional[str] = None) -> str:
        """
        Builds the exact Egyptian Arabic welcome confirmation message specified in Section 4 (Stage 1, Step 4) of the PDF:
        'أهلاً بك يا [اسم العميل]، شكراً لطلبك من متجرنا. حابين نأكد معاك أوردر [اسم المنتج] وتفاصيل الشحن. هل العنوان الحالي صحيح؟'
        """
        s_name = store_name or settings.DEFAULT_STORE_NAME
        products_str = order.products_summary_arabic()
        return (
            f"أهلاً بك يا {order.customer_name}، شكراً لطلبك من {s_name}. "
            f"حابين نأكد معاك أوردر [{products_str}] بإجمالي {order.total_amount} ج.م "
            f"وتفاصيل الشحن على عنوانك: ({order.shipping_address}). هل العنوان الحالي صحيح؟"
        )

    @staticmethod
    def build_anti_ghosting_reminder(order: OrderModel) -> str:
        """Builds the single 6-hour anti-ghosting reminder message (Section 5 of PDF)."""
        return (
            f"مساء الخير يا {order.customer_name} 👋، بنفكرك بخصوص أوردر [{order.products_summary_arabic()}] "
            f"عشان نجهزه للشحن النهاردة. يا ريت تأكد علينا لو العنوان ({order.shipping_address}) مظبوط أو لو حابب أي تعديل!"
        )

    def send_text_message(
        self,
        phone_or_chat_id: str,
        text: str,
        order_id: Optional[int] = None,
        simulate_typing: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """
        Sends a WhatsApp text message via OpenWA REST API:
        POST /api/sessions/{sessionId}/messages/send-text
        """
        if not text or not text.strip():
            raise OpenWAGatewayError("Message text cannot be empty.", status_code=400)

        chat_id = format_openwa_chat_id(phone_or_chat_id)
        typing_flag = self.cfg.OPENWA_SIMULATE_TYPING if simulate_typing is None else simulate_typing

        payload = {
            "chatId": chat_id,
            "text": text.strip(),
            "simulateTyping": typing_flag,
        }

        if self.cfg.OPENWA_MOCK_MODE:
            record = {
                "status": "mock_sent",
                "sessionId": self.session_id,
                "engine": self.cfg.OPENWA_ENGINE_TYPE,
                "chatId": chat_id,
                "text": text.strip(),
                "messageId": f"mock-msg-{len(self.sent_messages_log) + 1}",
            }
            self.sent_messages_log.append(record)
            trace_buffer.record(
                stage="openwa_send",
                message=f"Sent WhatsApp message to {chat_id} (Mock Mode)",
                order_id=order_id,
                metadata={"chatId": chat_id, "engine": self.cfg.OPENWA_ENGINE_TYPE},
            )
            return record

        url = f"{self.base_url}/api/sessions/{self.session_id}/messages/send-text"
        try:
            with httpx.Client(transport=self.transport, timeout=15.0) as client:
                resp = client.post(url, headers=self._headers(), json=payload)
                if resp.status_code >= 400:
                    raise OpenWAGatewayError(
                        f"OpenWA send-text failed with HTTP {resp.status_code}: {resp.text}",
                        status_code=resp.status_code,
                    )
                data = resp.json()
                self.sent_messages_log.append(data)
                trace_buffer.record(
                    stage="openwa_send",
                    message=f"Sent WhatsApp message to {chat_id} via OpenWA Gateway",
                    order_id=order_id,
                    metadata={"chatId": chat_id, "http_status": resp.status_code},
                )
                return data
        except httpx.RequestError as exc:
            raise OpenWAGatewayError(f"Could not connect to OpenWA Gateway at {url}: {exc}") from exc
