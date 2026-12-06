"""
Pydantic Schemas for OpenWA Incoming Webhooks (/api/whatsapp/incoming).
Handles both text messages and media/voice note messages (ptt / audio).
"""
from typing import Any, Dict, Optional
from pydantic import BaseModel, Field


class OpenWAMessageDataSchema(BaseModel):
    id: Optional[str] = Field(default=None)
    chatId: Optional[str] = Field(default=None)
    sender: Optional[str] = Field(default=None)
    from_number: Optional[str] = Field(default=None, alias="from")
    body: Optional[str] = Field(default="")
    type: str = Field(default="chat")  # 'chat', 'ptt', 'audio', 'voice'
    hasMedia: bool = Field(default=False)
    fromMe: bool = Field(default=False)
    isGroup: bool = Field(default=False)
    mediaUrl: Optional[str] = Field(default=None)
    mediaBase64: Optional[str] = Field(default=None)
    mimeType: Optional[str] = Field(default=None)


class OpenWAWebhookEnvelopeSchema(BaseModel):
    event: str = Field(default="message.received")
    sessionId: Optional[str] = Field(default="cod-confirmator-session")
    data: Dict[str, Any] = Field(default_factory=dict)
