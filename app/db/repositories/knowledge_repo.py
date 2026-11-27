"""
Store_Knowledge Repository Module.
Manages store policies, shipping rates, return rules, and upsell catalog items for Hybrid RAG.
"""
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from app.db.session import DatabaseManager, db_manager
from app.models.store_knowledge import StoreKnowledgeModel


class KnowledgeRepository:
    """Data access layer for the Store_Knowledge table."""

    def __init__(self, manager: Optional[DatabaseManager] = None):
        self.db = manager or db_manager

    def _row_to_model(self, row: Any) -> StoreKnowledgeModel:
        data = dict(row)
        kw = data.get("keywords", "[]")
        meta = data.get("metadata", "{}")
        return StoreKnowledgeModel(
            id=int(data["id"]),
            topic=str(data["topic"]),
            content=str(data["content"]),
            keywords=json.loads(kw) if isinstance(kw, str) else kw,
            category=str(data.get("category", "policy")),
            metadata=json.loads(meta) if isinstance(meta, str) else meta,
            updated_at=str(data["updated_at"]),
        )

    def upsert(self, item: StoreKnowledgeModel) -> StoreKnowledgeModel:
        now = datetime.now(timezone.utc).isoformat()
        kw_json = json.dumps(item.keywords, ensure_ascii=False)
        meta_json = json.dumps(item.metadata, ensure_ascii=False)

        with self.db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT id FROM Store_Knowledge WHERE topic = ?", (item.topic,))
            existing = cur.fetchone()
            if existing:
                item_id = int(existing["id"])
                cur.execute(
                    """
                    UPDATE Store_Knowledge
                    SET content = ?, keywords = ?, category = ?, metadata = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (item.content, kw_json, item.category, meta_json, now, item_id),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO Store_Knowledge (topic, content, keywords, category, metadata, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (item.topic, item.content, kw_json, item.category, meta_json, now),
                )
                item_id = cur.lastrowid

        return self.get_by_id(item_id)

    def get_by_id(self, item_id: int) -> StoreKnowledgeModel:
        with self.db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT * FROM Store_Knowledge WHERE id = ?", (item_id,))
            row = cur.fetchone()
            if not row:
                raise KeyError(f"Store_Knowledge item {item_id} not found.")
            return self._row_to_model(row)

    def list_all(self, category: Optional[str] = None) -> List[StoreKnowledgeModel]:
        with self.db.get_connection() as conn:
            cur = conn.cursor()
            if category:
                cur.execute("SELECT * FROM Store_Knowledge WHERE category = ? ORDER BY id ASC", (category,))
            else:
                cur.execute("SELECT * FROM Store_Knowledge ORDER BY id ASC")
            return [self._row_to_model(r) for r in cur.fetchall()]

    def seed_default_egyptian_store_policies(self) -> List[StoreKnowledgeModel]:
        """Seeds realistic Egyptian e-commerce policies and upsell products if empty."""
        defaults = [
            StoreKnowledgeModel(
                topic="سياسة الشحن والتوصيل في مصر",
                content="التوصيل للقاهرة والجيزة خلال 24 إلى 48 ساعة عمل بسعر شحن 50 جنيه. التوصيل لمحافظات الدلتا والإسكندرية والمنوفية وطنطا خلال 2 إلى 3 أيام عمل بسعر 65 جنيه. التوصيل لمحافظات الصعيد خلال 3 إلى 5 أيام عمل بسعر 80 جنيه. متاح المعاينة عند الاستلام قبل الدفع.",
                keywords=["شحن", "توصيل", "مصاريف", "القاهرة", "الجيزة", "المنوفية", "معاينة", "كام يوم", "بكام الشحن"],
                category="shipping",
            ),
            StoreKnowledgeModel(
                topic="سياسة الاستبدال والاسترجاع والضمان",
                content="يحق للعميل استبدال أو استرجاع المنتج خلال 14 يوم من تاريخ الاستلام بشرط وجود المنتج في حالته الأصلية. في حالة وجود عيب صناعة يتم الاستبدال مجاناً بالكامل دون أي مصاريف شحن إضافية.",
                keywords=["استرجاع", "استبدال", "ترجيع", "ضمان", "عيب", "مقاس", "14 يوم"],
                category="return",
            ),
            StoreKnowledgeModel(
                topic="طرق الدفع المتاحة",
                content="متاح الدفع كاش عند الاستلام (COD) لمندوب شركة الشحن، ومتاح أيضاً التحويل عبر إنستا باي (InstaPay) أو فودافون كاش عند الاستلام.",
                keywords=["دفع", "كاش", "فيزا", "انستا باي", "فودافون كاش", "استلام"],
                category="policy",
            ),
            StoreKnowledgeModel(
                topic="عرض الإضافة الخاص (Upsell Offer)",
                content="عرض حصري عند تأكيد الأوردر اليوم: يمكنك إضافة 'باور بانك سريع 10000mAh' أو 'حقيبة حماية مقاومة للمياه' بخصم 50% بسعر 199 جنيه فقط بدلاً من 400 جنيه مع شحن مجاني على الإضافة.",
                keywords=["عرض", "خصم", "اضافة", "باور بانك", "حقيبة", "هدية", "upsell"],
                category="upsell_catalog",
                metadata={"product_id": "UPSELL-199", "name": "عرض الإضافة الذكية بخصم 50%", "unit_price": 199.0},
            ),
        ]
        seeded = []
        for item in defaults:
            seeded.append(self.upsert(item))
        return seeded
