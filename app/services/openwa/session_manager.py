"""
OpenWA Session & Webhook Manager.
Manages session creation, startup, QR retrieval, and webhook registration on OpenWA Gateway
(Choice 1C: configurable engine `whatsapp-web.js` or `baileys` + `SEND_PACING_ENABLED`).
"""
from typing import Any, Dict, List, Optional
import httpx
from app.core.config import Settings, settings
from app.core.exceptions import OpenWAGatewayError


class OpenWASessionManager:
    """Manages lifecycle of OpenWA sessions and webhook subscriptions."""

    def __init__(self, config: Optional[Settings] = None, transport: Optional[httpx.BaseTransport] = None):
        self.cfg = config or settings
        self.base_url = self.cfg.OPENWA_BASE_URL.rstrip("/")
        self.session_id = self.cfg.OPENWA_SESSION_ID
        self.transport = transport

    def _headers(self) -> Dict[str, str]:
        return {
            "Content-Type": "application/json",
            "X-API-Key": self.cfg.OPENWA_API_KEY,
        }

    def get_engine_profile_info(self) -> Dict[str, Any]:
        """Returns technical profile and RAM footprint for the active OpenWA engine (Choice 1C)."""
        engine = self.cfg.OPENWA_ENGINE_TYPE
        if engine == "whatsapp-web.js":
            return {
                "engine": "whatsapp-web.js",
                "ban_risk": "Low (Real headless Chromium browser)",
                "estimated_ram_mb": "300-500 MB per session",
                "send_pacing_enabled": self.cfg.OPENWA_SEND_PACING_ENABLED,
                "simulate_typing": self.cfg.OPENWA_SIMULATE_TYPING,
            }
        return {
            "engine": "baileys",
            "ban_risk": "Medium (Direct multi-device WebSocket protocol)",
            "estimated_ram_mb": "30-80 MB per session",
            "send_pacing_enabled": self.cfg.OPENWA_SEND_PACING_ENABLED,
            "simulate_typing": self.cfg.OPENWA_SIMULATE_TYPING,
        }

    def create_or_start_session(self) -> Dict[str, Any]:
        if self.cfg.OPENWA_MOCK_MODE:
            return {
                "sessionId": self.session_id,
                "status": "CONNECTED",
                "engine": self.cfg.OPENWA_ENGINE_TYPE,
                "mock": True,
            }
        create_url = f"{self.base_url}/api/sessions"
        start_url = f"{self.base_url}/api/sessions/{self.session_id}/start"
        try:
            with httpx.Client(transport=self.transport, timeout=15.0) as client:
                client.post(
                    create_url,
                    headers=self._headers(),
                    json={"name": self.session_id, "engine": self.cfg.OPENWA_ENGINE_TYPE},
                )
                resp = client.post(start_url, headers=self._headers())
                if resp.status_code >= 400:
                    raise OpenWAGatewayError(f"Failed to start OpenWA session: HTTP {resp.status_code}", status_code=resp.status_code)
                return resp.json()
        except httpx.RequestError as exc:
            raise OpenWAGatewayError(f"Network error contacting OpenWA session API: {exc}") from exc

    def get_qr_code(self) -> Dict[str, Any]:
        if self.cfg.OPENWA_MOCK_MODE:
            return {"sessionId": self.session_id, "status": "qr_ready", "qr": "mock_qr_data_base64"}
        url = f"{self.base_url}/api/sessions/{self.session_id}/qr"
        try:
            with httpx.Client(transport=self.transport, timeout=10.0) as client:
                resp = client.get(url, headers=self._headers())
                if resp.status_code >= 400:
                    raise OpenWAGatewayError(f"Failed to fetch QR code: HTTP {resp.status_code}", status_code=resp.status_code)
                return resp.json()
        except httpx.RequestError as exc:
            raise OpenWAGatewayError(f"Network error fetching QR code: {exc}") from exc

    def register_webhook(
        self,
        webhook_url: str,
        events: Optional[List[str]] = None,
        ignore_groups: bool = True,
    ) -> Dict[str, Any]:
        """
        Registers the FastAPI `/api/whatsapp/incoming` webhook on OpenWA with HMAC secret
        and smart pre-dispatch filters to ignore group messages (`isGroup == false`).
        """
        subscribed_events = events or ["message.received", "session.status"]
        payload: Dict[str, Any] = {
            "url": webhook_url,
            "events": subscribed_events,
            "secret": self.cfg.OPENWA_WEBHOOK_SECRET,
        }
        if ignore_groups:
            payload["filters"] = {
                "conditions": [
                    {"field": "isGroup", "operator": "is", "value": ["false"]},
                    {"field": "fromMe", "operator": "is", "value": ["false"]},
                ]
            }

        if self.cfg.OPENWA_MOCK_MODE:
            return {"status": "webhook_registered_mock", "config": payload}

        url = f"{self.base_url}/api/sessions/{self.session_id}/webhooks"
        try:
            with httpx.Client(transport=self.transport, timeout=15.0) as client:
                resp = client.post(url, headers=self._headers(), json=payload)
                if resp.status_code >= 400:
                    raise OpenWAGatewayError(f"Webhook registration failed: HTTP {resp.status_code}", status_code=resp.status_code)
                return resp.json()
        except httpx.RequestError as exc:
            raise OpenWAGatewayError(f"Network error registering webhook: {exc}") from exc
