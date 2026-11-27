"""
Chat_History Repository Module.
Manages conversation history per order for LLM context window retrieval.
"""
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from app.db.session import DatabaseManager, db_manager
from app.models.chat_history import ChatHistoryModel, SenderType


class ChatRepository:
    """Data access layer for the Chat_History table."""

    def __init__(self, manager: Optional[DatabaseManager] = None):
        self.db = manager or db_manager

    def _row_to_model(self, row: Any) -> ChatHistoryModel:
        data = dict(row)
        return ChatHistoryModel(
            message_id=int(data["message_id"]),
            order_id=int(data["order_id"]),
            sender_type=SenderType(data["sender_type"]),
            message_text=str(data["message_text"]),
            media_type=str(data.get("media_type", "text")),
            external_message_id=data.get("external_message_id"),
            timestamp=str(data["timestamp"]),
        )

    def add_message(
        self,
        order_id: int,
        sender_type: SenderType,
        message_text: str,
        media_type: str = "text",
        external_message_id: Optional[str] = None,
    ) -> ChatHistoryModel:
        now = datetime.now(timezone.utc).isoformat()
        sender_val = sender_type.value if isinstance(sender_type, SenderType) else str(sender_type)
        with self.db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO Chat_History (
                    order_id, sender_type, message_text, media_type, external_message_id, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (order_id, sender_val, message_text, media_type, external_message_id, now),
            )
            msg_id = cur.lastrowid
        return ChatHistoryModel(
            message_id=msg_id,
            order_id=order_id,
            sender_type=SenderType(sender_val),
            message_text=message_text,
            media_type=media_type,
            external_message_id=external_message_id,
            timestamp=now,
        )

    def get_history_for_order(self, order_id: int, limit: int = 50) -> List[ChatHistoryModel]:
        with self.db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT * FROM Chat_History
                WHERE order_id = ?
                ORDER BY message_id ASC
                LIMIT ?
                """,
                (order_id, limit),
            )
            rows = cur.fetchall()
            return [self._row_to_model(r) for r in rows]

    def format_as_llm_transcript(self, order_id: int, limit: int = 20) -> List[Dict[str, str]]:
        """Formats order chat history as a structured list of role/content turns for Gemini & Groq."""
        messages = self.get_history_for_order(order_id, limit=limit)
        transcript: List[Dict[str, str]] = []
        for m in messages:
            role = "user" if m.sender_type == SenderType.USER else "assistant"
            prefix = "[بصمة صوتية مفرغة] " if m.media_type == "audio" and role == "user" else ""
            transcript.append({"role": role, "content": f"{prefix}{m.message_text}"})
        return transcript

    def count_user_replies(self, order_id: int) -> int:
        with self.db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT COUNT(*) as cnt FROM Chat_History WHERE order_id = ? AND sender_type = 'user'",
                (order_id,),
            )
            row = cur.fetchone()
            return int(row["cnt"]) if row else 0

    def has_external_message_id(self, external_message_id: str) -> bool:
        """Checks if an incoming OpenWA message ID was already processed (Idempotency guard)."""
        if not external_message_id:
            return False
        with self.db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT 1 FROM Chat_History WHERE external_message_id = ? LIMIT 1",
                (external_message_id,),
            )
            return cur.fetchone() is not None
