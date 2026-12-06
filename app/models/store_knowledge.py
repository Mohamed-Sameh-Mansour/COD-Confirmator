"""
Store_Knowledge Domain Model (Section 6 of PDF Specification: Store_Knowledge Table).
Fields: id, topic, content, keywords, category, updated_at.
"""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


@dataclass
class StoreKnowledgeModel:
    """Represents a row in the Store_Knowledge table used by the Hybrid RAG engine."""
    topic: str
    content: str
    keywords: List[str] = field(default_factory=list)
    category: str = "policy"  # 'policy', 'shipping', 'return', 'upsell_catalog', 'faq'
    metadata: Dict[str, Any] = field(default_factory=dict)
    id: Optional[int] = None
    updated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "topic": self.topic,
            "content": self.content,
            "keywords": self.keywords,
            "category": self.category,
            "metadata": self.metadata,
            "updated_at": self.updated_at,
        }
