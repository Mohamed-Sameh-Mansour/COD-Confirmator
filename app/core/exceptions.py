"""
Custom Domain Exceptions for COD Confirmator V3.0.
"""
from typing import Any, Dict, Optional


class CODConfirmatorError(Exception):
    """Base exception for all COD Confirmator errors."""

    def __init__(self, message: str, code: str = "INTERNAL_ERROR", status_code: int = 500, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details or {}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "error": self.code,
            "message": self.message,
            "status_code": self.status_code,
            "details": self.details,
        }


class WebhookSignatureError(CODConfirmatorError):
    """Raised when HMAC-SHA256 or token verification fails on incoming webhooks."""

    def __init__(self, message: str = "Invalid webhook signature or authentication token.", details: Optional[Dict[str, Any]] = None):
        super().__init__(message=message, code="WEBHOOK_SIGNATURE_INVALID", status_code=401, details=details)


class StorePayloadValidationError(CODConfirmatorError):
    """Raised when an incoming Shopify, WooCommerce, JSON, or CSV order payload is malformed."""

    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(message=message, code="INVALID_STORE_PAYLOAD", status_code=422, details=details)


class OrderNotFoundError(CODConfirmatorError):
    """Raised when a requested order does not exist in the database."""

    def __init__(self, identifier: Any):
        super().__init__(
            message=f"Order '{identifier}' was not found.",
            code="ORDER_NOT_FOUND",
            status_code=404,
            details={"identifier": str(identifier)},
        )


class OpenWAGatewayError(CODConfirmatorError):
    """Raised when communicating with the OpenWA REST API Gateway fails."""

    def __init__(self, message: str, status_code: int = 502, details: Optional[Dict[str, Any]] = None):
        super().__init__(message=message, code="OPENWA_GATEWAY_ERROR", status_code=status_code, details=details)


class AudioTranscriptionError(CODConfirmatorError):
    """Raised when voice note validation or Groq Whisper STT transcription fails."""

    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(message=message, code="AUDIO_TRANSCRIPTION_ERROR", status_code=502, details=details)


class AIAgentExecutionError(CODConfirmatorError):
    """Raised when both primary (Gemini) and fallback (Groq) AI agents fail to process a turn."""

    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(message=message, code="AI_AGENT_ERROR", status_code=503, details=details)


class RateLimitExceededError(CODConfirmatorError):
    """Raised when the Anti-Ban protocol blocks immediate sending due to hourly warm-up limits."""

    def __init__(self, message: str = "Hourly warm-up rate limit reached. Task queued for delayed execution.", details: Optional[Dict[str, Any]] = None):
        super().__init__(message=message, code="ANTI_BAN_RATE_LIMIT", status_code=429, details=details)
