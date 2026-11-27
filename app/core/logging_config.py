"""
Structured Logging & Agent Trace Recorder for COD Confirmator V3.0.
Provides real-time thinking traces and tool call logs for the Beautiful UI Dashboard.
"""
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


class AgentTraceBuffer:
    """In-memory ring buffer storing recent AI thinking states, tool calls, and system events for the UI."""

    def __init__(self, max_entries: int = 200):
        self.max_entries = max_entries
        self._entries: List[Dict[str, Any]] = []

    def record(
        self,
        stage: str,
        message: str,
        order_id: Optional[int] = None,
        tool_name: Optional[str] = None,
        status: str = "completed",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        entry = {
            "id": len(self._entries) + 1,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "stage": stage,
            "message": message,
            "order_id": order_id,
            "tool_name": tool_name,
            "status": status,
            "metadata": metadata or {},
        }
        self._entries.append(entry)
        if len(self._entries) > self.max_entries:
            self._entries.pop(0)
        return entry

    def get_recent(self, limit: int = 50, order_id: Optional[int] = None) -> List[Dict[str, Any]]:
        items = self._entries
        if order_id is not None:
            items = [e for e in items if e.get("order_id") == order_id]
        return list(reversed(items[-limit:]))

    def clear(self) -> None:
        self._entries.clear()


trace_buffer = AgentTraceBuffer()


def get_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter(
            "[%(asctime)s] [%(levelname)s] [%(name)s]: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger
