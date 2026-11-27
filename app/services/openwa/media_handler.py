"""
OpenWA Media & Voice Note Downloader.
Extracts inline Base64 audio payloads or downloads media files from OpenWA Gateway endpoints.
"""
import base64
from typing import Any, Dict, Optional, Tuple
import httpx
from app.core.config import Settings, settings
from app.core.exceptions import AudioTranscriptionError, OpenWAGatewayError


class OpenWAMediaHandler:
    """Downloads or decodes voice notes (PTT / Audio) arriving from OpenWA webhooks."""

    def __init__(self, config: Optional[Settings] = None, transport: Optional[httpx.BaseTransport] = None):
        self.cfg = config or settings
        self.base_url = self.cfg.OPENWA_BASE_URL.rstrip("/")
        self.transport = transport

    def is_voice_message(self, webhook_data: Dict[str, Any]) -> bool:
        """Checks if an OpenWA message event represents a voice note or audio clip."""
        msg_type = str(webhook_data.get("type", "")).lower()
        mime_type = str(webhook_data.get("mimeType") or webhook_data.get("mimetype") or "").lower()
        if msg_type in ("ptt", "audio", "voice"):
            return True
        if mime_type.startswith("audio/"):
            return True
        return False

    def extract_audio_bytes(self, webhook_data: Dict[str, Any]) -> Tuple[bytes, str]:
        """
        Extracts raw audio bytes and filename extension from an OpenWA webhook payload.
        Supports:
        1. Inline Base64 (`mediaBase64` or `media.data` returned inline by OpenWA)
        2. Remote URL (`mediaUrl` or `/api/sessions/{sessionId}/messages/{messageId}/media`)
        """
        mime = str(webhook_data.get("mimeType") or webhook_data.get("mimetype") or "audio/ogg").lower()
        ext = "ogg"
        if "mp3" in mime or "mpeg" in mime:
            ext = "mp3"
        elif "wav" in mime:
            ext = "wav"
        elif "mp4" in mime or "m4a" in mime:
            ext = "m4a"

        # 1. Check inline base64
        b64_data = webhook_data.get("mediaBase64")
        if not b64_data and isinstance(webhook_data.get("media"), dict):
            b64_data = webhook_data["media"].get("data")

        if b64_data and isinstance(b64_data, str):
            clean_b64 = b64_data.split(",", 1)[-1].strip()
            try:
                raw_bytes = base64.b64decode(clean_b64)
                if not raw_bytes:
                    raise AudioTranscriptionError("Decoded inline audio base64 is empty.")
                return raw_bytes, f"voice_note.{ext}"
            except Exception as exc:
                raise AudioTranscriptionError(f"Invalid base64 audio data from OpenWA: {exc}") from exc

        # 2. Check mediaUrl or message media endpoint
        media_url = webhook_data.get("mediaUrl")
        msg_id = webhook_data.get("id")
        if not media_url and msg_id:
            media_url = f"{self.base_url}/api/sessions/{self.cfg.OPENWA_SESSION_ID}/messages/{msg_id}/media"

        if not media_url:
            raise AudioTranscriptionError("Voice message contains neither inline base64 nor a mediaUrl.")

        try:
            with httpx.Client(transport=self.transport, timeout=20.0) as client:
                resp = client.get(media_url, headers={"X-API-Key": self.cfg.OPENWA_API_KEY})
                if resp.status_code >= 400:
                    raise OpenWAGatewayError(f"Failed to download audio from OpenWA: HTTP {resp.status_code}", status_code=resp.status_code)
                if not resp.content:
                    raise AudioTranscriptionError("Downloaded audio file from OpenWA is empty (0 bytes).")
                return resp.content, f"voice_note.{ext}"
        except httpx.RequestError as exc:
            raise OpenWAGatewayError(f"Network error downloading media from OpenWA: {exc}") from exc
