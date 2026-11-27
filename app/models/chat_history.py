"""
Chat_History Domain Model (Section 6 of PDF Specification: Chat_History Table).
Fields: message_id, order_id, sender_type (user/bot/system), message_text, media_type, timestamp.
"""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, Optional


class SenderType(str, Enum):
    USER = "user"
    BOT = "bot"
    SYSTEM = "system"


@dataclass
class ChatHistoryModel:
    """Represents a row in the Chat_History table for LLM context memory."""
    order_id: int
    sender_type: SenderType
    message_text: str
    media_type: str = "text"  # 'text' or 'audio'
    external_message_id: Optional[str] = None
    message_id: Optional[int] = None
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> Dict[str, Any]:
        return {
            "message_id": self.message_id,
            "order_id": self.order_id,
            "sender_type": self.sender_type.value if isinstance(self.sender_type, SenderType) else str(self.sender_type),
            "message_text": self.message_text,
            "media_type": self.media_type,
            "external_message_id": self.external_message_id,
            "timestamp": self.timestamp,
        }
