"""
OpenWA Session & Webhook Manager.
Manages session creation, startup, QR retrieval, and webhook registration on OpenWA Gateway
(Choice 1C: configurable engine `whatsapp-web.js` or `baileys` + `SEND_PACING_ENABLED`).
"""
from typing import Any, Dict, List, Optional
import httpx
from app.core.config import Settings, settings
from app.core.exceptions import OpenWAGatewayError


def _as_session_list(resp: "httpx.Response") -> List[Dict[str, Any]]:
    """Extracts a list of session dicts from a `GET /api/sessions` response (tolerant of unexpected shapes)."""
    if resp.status_code >= 400:
        return []
    try:
        body = resp.json()
    except ValueError:
        return []
    if isinstance(body, dict):
        body = body.get("data") or body.get("sessions") or []
    return [item for item in body if isinstance(item, dict)] if isinstance(body, list) else []


def resolve_openwa_session_id(
    cfg: Settings,
    transport: Optional[httpx.BaseTransport] = None,
    create_if_missing: bool = False,
) -> str:
    """
    OpenWA identifies a session by a server-generated ID (UUID) while we configure it by NAME (OPENWA_SESSION_ID).
    This looks the session up by name and returns its real ID to be used in `/api/sessions/{sessionId}/...` URLs.
    If it does not exist and `create_if_missing` is True, it is created first.
    Falls back to the configured name when the lookup is not possible (OpenWA may accept the name directly).
    """
    name = cfg.OPENWA_SESSION_ID
    if cfg.OPENWA_MOCK_MODE:
        return name
    base_url = cfg.OPENWA_BASE_URL.rstrip("/")
    headers = {"Content-Type": "application/json", "X-API-Key": cfg.OPENWA_API_KEY}
    try:
        with httpx.Client(transport=transport, timeout=15.0) as client:
            for item in _as_session_list(client.get(f"{base_url}/api/sessions", headers=headers)):
                if item.get("name") == name and item.get("id"):
                    return str(item["id"])
            if create_if_missing:
                created = client.post(f"{base_url}/api/sessions", headers=headers, json={"name": name})
                if created.status_code >= 400:
                    raise OpenWAGatewayError(
                        f"Failed to create OpenWA session '{name}': HTTP {created.status_code}: {created.text[:300]}",
                        status_code=created.status_code,
                    )
                new_id = created.json().get("id")
                if new_id:
                    return str(new_id)
    except httpx.RequestError as exc:
        raise OpenWAGatewayError(f"Network error contacting OpenWA session API: {exc}") from exc
    return name


class OpenWASessionManager:
    """Manages lifecycle of OpenWA sessions and webhook subscriptions."""

    def __init__(self, config: Optional[Settings] = None, transport: Optional[httpx.BaseTransport] = None):
        self.cfg = config or settings
        self.base_url = self.cfg.OPENWA_BASE_URL.rstrip("/")
        self.session_id = self.cfg.OPENWA_SESSION_ID
        self.transport = transport
        self._resolved_session_id: Optional[str] = None

    def _session_path_id(self, create_if_missing: bool = False) -> str:
        """Real OpenWA session ID for URLs (looked up by name once, then cached)."""
        if self._resolved_session_id:
            return self._resolved_session_id
        resolved = resolve_openwa_session_id(self.cfg, self.transport, create_if_missing=create_if_missing)
        if resolved != self.session_id:
            self._resolved_session_id = resolved
        return resolved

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
        session_id = self._session_path_id(create_if_missing=True)
        start_url = f"{self.base_url}/api/sessions/{session_id}/start"
        try:
            # whatsapp-web.js needs a while to launch Chromium and produce the QR code
            with httpx.Client(transport=self.transport, timeout=90.0) as client:
                resp = client.post(start_url, headers=self._headers())
                if resp.status_code == 409:  # already started
                    return {"id": session_id, "name": self.session_id, "status": "already_started"}
                if resp.status_code >= 400:
                    raise OpenWAGatewayError(
                        f"Failed to start OpenWA session: HTTP {resp.status_code}: {resp.text[:300]}",
                        status_code=resp.status_code,
                    )
                return resp.json()
        except httpx.RequestError as exc:
            raise OpenWAGatewayError(f"Network error contacting OpenWA session API: {exc}") from exc

    def get_qr_code(self) -> Dict[str, Any]:
        if self.cfg.OPENWA_MOCK_MODE:
            return {"sessionId": self.session_id, "status": "qr_ready", "qr": "mock_qr_data_base64"}
        url = f"{self.base_url}/api/sessions/{self._session_path_id()}/qr"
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

        url = f"{self.base_url}/api/sessions/{self._session_path_id()}/webhooks"
        try:
            with httpx.Client(transport=self.transport, timeout=15.0) as client:
                # Idempotent: running the init script twice must not register the same URL twice
                existing = client.get(url, headers=self._headers())
                if existing.status_code < 400:
                    try:
                        listed = existing.json()
                    except ValueError:
                        listed = []
                    if isinstance(listed, dict):
                        listed = listed.get("data") or listed.get("webhooks") or []
                    for item in listed if isinstance(listed, list) else []:
                        if isinstance(item, dict) and item.get("url") == webhook_url:
                            return {**item, "status": "already_registered"}

                resp = client.post(url, headers=self._headers(), json=payload)
                if resp.status_code == 400 and "filters" in payload:
                    # Filter syntax not accepted by this OpenWA version: retry without it
                    # (the FastAPI endpoint ignores group / self messages by itself anyway).
                    payload.pop("filters")
                    resp = client.post(url, headers=self._headers(), json=payload)
                if resp.status_code >= 400:
                    raise OpenWAGatewayError(
                        f"Webhook registration failed: HTTP {resp.status_code}: {resp.text[:300]}",
                        status_code=resp.status_code,
                    )
                return resp.json()
        except httpx.RequestError as exc:
            raise OpenWAGatewayError(f"Network error registering webhook: {exc}") from exc
