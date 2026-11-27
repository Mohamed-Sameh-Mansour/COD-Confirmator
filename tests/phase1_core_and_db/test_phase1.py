"""
Phase 1 Comprehensive Unit Test Suite.
Contains 6 to 8 tests for EACH file in Phase 1:
1. app/core/config.py (7 tests)
2. app/core/security.py (9 tests)
3. app/core/exceptions.py & logging_config.py (6 tests)
4. app/db/session.py & models (6 tests)
5. app/db/repositories/order_repo.py (8 tests)
6. app/db/repositories/chat_repo.py (6 tests)
7. app/db/repositories/knowledge_repo.py (6 tests)
Total Phase 1 Tests: 48 tests.
"""
import unittest
from app.core.config import Settings
from app.core.exceptions import (
    CODConfirmatorError,
    WebhookSignatureError,
    StorePayloadValidationError,
    OrderNotFoundError,
    OpenWAGatewayError,
    RateLimitExceededError,
)
from app.core.logging_config import AgentTraceBuffer
from app.core.security import (
    compute_hmac_sha256_hex,
    compute_hmac_sha256_base64,
    verify_openwa_signature,
    verify_store_signature,
    normalize_egyptian_phone,
    format_openwa_chat_id,
    extract_phone_from_chat_id,
)
from app.db.session import DatabaseManager
from app.db.repositories.order_repo import OrderRepository
from app.db.repositories.chat_repo import ChatRepository
from app.db.repositories.knowledge_repo import KnowledgeRepository
from app.models.order import CartItem, OrderModel, OrderStatus
from app.models.chat_history import SenderType
from app.models.store_knowledge import StoreKnowledgeModel


class TestConfigModule(unittest.TestCase):
    """7 tests for app/core/config.py"""

    def test_default_settings_initialization(self):
        cfg = Settings()
        self.assertIn("COD Confirmator", cfg.APP_NAME)
        self.assertIn(cfg.OPENWA_ENGINE_TYPE, ("whatsapp-web.js", "baileys"))

    def test_custom_overrides_applied(self):
        cfg = Settings(OPENWA_ENGINE_TYPE="baileys", HOURLY_WARMUP_MESSAGE_LIMIT=35)
        self.assertEqual(cfg.OPENWA_ENGINE_TYPE, "baileys")
        self.assertEqual(cfg.HOURLY_WARMUP_MESSAGE_LIMIT, 35)

    def test_validate_config_passes_on_valid_settings(self):
        cfg = Settings(
            OPENWA_ENGINE_TYPE="whatsapp-web.js",
            THROTTLE_MIN_DELAY_SECONDS=15,
            THROTTLE_MAX_DELAY_SECONDS=30,
            HOURLY_WARMUP_MESSAGE_LIMIT=20,
            ANTI_GHOSTING_HOURS=6.0,
            FALLBACK_MANUAL_CALL_HOURS=24.0,
        )
        self.assertEqual(cfg.validate_config(), [])

    def test_validate_config_catches_invalid_engine_type(self):
        cfg = Settings(OPENWA_ENGINE_TYPE="invalid-engine")
        issues = cfg.validate_config()
        self.assertTrue(any("OPENWA_ENGINE_TYPE" in i for i in issues))

    def test_validate_config_catches_invalid_throttle_range(self):
        cfg = Settings(THROTTLE_MIN_DELAY_SECONDS=40, THROTTLE_MAX_DELAY_SECONDS=15)
        issues = cfg.validate_config()
        self.assertTrue(any("THROTTLE_MAX_DELAY_SECONDS" in i for i in issues))

    def test_validate_config_catches_invalid_fallback_hours(self):
        cfg = Settings(ANTI_GHOSTING_HOURS=12.0, FALLBACK_MANUAL_CALL_HOURS=6.0)
        issues = cfg.validate_config()
        self.assertTrue(any("FALLBACK_MANUAL_CALL_HOURS" in i for i in issues))

    def test_is_production_flag_detection(self):
        prod_cfg = Settings(ENVIRONMENT="production")
        dev_cfg = Settings(ENVIRONMENT="development")
        self.assertTrue(prod_cfg.is_production())
        self.assertFalse(dev_cfg.is_production())


class TestSecurityModule(unittest.TestCase):
    """9 tests for app/core/security.py"""

    def test_normalize_egyptian_local_phone_010(self):
        self.assertEqual(normalize_egyptian_phone("01012345678"), "201012345678")

    def test_normalize_egyptian_phone_with_plus_and_spaces(self):
        self.assertEqual(normalize_egyptian_phone("+20 11 2345 6789"), "201123456789")

    def test_normalize_egyptian_phone_with_0020_prefix(self):
        self.assertEqual(normalize_egyptian_phone("00201234567890"), "201234567890")

    def test_normalize_egyptian_phone_rejects_short_invalid(self):
        with self.assertRaises(StorePayloadValidationError):
            normalize_egyptian_phone("12345")

    def test_format_openwa_chat_id_appends_c_us(self):
        self.assertEqual(format_openwa_chat_id("01555667788"), "201555667788@c.us")

    def test_format_openwa_chat_id_rejects_group_id(self):
        with self.assertRaises(StorePayloadValidationError):
            format_openwa_chat_id("12036302555@g.us")

    def test_extract_phone_from_chat_id_rejects_unmapped_lid(self):
        with self.assertRaises(StorePayloadValidationError):
            extract_phone_from_chat_id("555000111@lid")

    def test_verify_openwa_hmac_signature_valid_and_invalid(self):
        payload = b'{"event":"message.received","data":{"body":"tamam"}}'
        secret = "test_openwa_secret"
        sig = compute_hmac_sha256_hex(secret, payload)
        self.assertTrue(verify_openwa_signature(payload, f"sha256={sig}", secret, dev_mode_skip=False))
        with self.assertRaises(WebhookSignatureError):
            verify_openwa_signature(payload, "sha256=deadbeef", secret, dev_mode_skip=False)

    def test_verify_store_hmac_base64_shopify_and_custom_token(self):
        payload = b'{"id": 998877, "total_price": "450.00"}'
        secret = "shopify_sec"
        b64_sig = compute_hmac_sha256_base64(secret, payload)
        self.assertTrue(verify_store_signature(payload, b64_sig, secret, platform="shopify", dev_mode_skip=False))
        self.assertTrue(verify_store_signature(payload, "my_token", "my_token", platform="custom", dev_mode_skip=False))


class TestExceptionsAndTraceModule(unittest.TestCase):
    """6 tests for app/core/exceptions.py and app/core/logging_config.py"""

    def test_custom_exception_serialization(self):
        err = OrderNotFoundError(4041)
        d = err.to_dict()
        self.assertEqual(d["code"] if "code" in d else d["error"], "ORDER_NOT_FOUND")
        self.assertEqual(d["status_code"], 404)

    def test_webhook_signature_error_status_401(self):
        err = WebhookSignatureError("Bad HMAC")
        self.assertEqual(err.status_code, 401)

    def test_openwa_gateway_error_status_502(self):
        err = OpenWAGatewayError("Gateway timeout")
        self.assertEqual(err.status_code, 502)

    def test_rate_limit_error_status_429(self):
        err = RateLimitExceededError()
        self.assertEqual(err.status_code, 429)

    def test_trace_buffer_records_and_filters_by_order(self):
        buf = AgentTraceBuffer(max_entries=10)
        buf.record("webhook", "Order received", order_id=1)
        buf.record("tool_call", "confirm_order executed", order_id=2, tool_name="confirm_order")
        self.assertEqual(len(buf.get_recent(order_id=2)), 1)
        self.assertEqual(buf.get_recent(order_id=2)[0]["tool_name"], "confirm_order")

    def test_trace_buffer_respects_max_entries_ring_limit(self):
        buf = AgentTraceBuffer(max_entries=3)
        for i in range(5):
            buf.record("step", f"msg-{i}")
        recent = buf.get_recent(limit=10)
        self.assertEqual(len(recent), 3)
        self.assertEqual(recent[0]["message"], "msg-4")


class TestDatabaseAndModelsModule(unittest.TestCase):
    """6 tests for app/db/session.py and domain models"""

    def setUp(self):
        self.db = DatabaseManager("sqlite:///:memory:")
        self.db.init_schema()

    def tearDown(self):
        self.db.close()

    def test_schema_creates_all_three_tables(self):
        with self.db.get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = {r["name"] for r in cur.fetchall()}
        self.assertIn("Orders", tables)
        self.assertIn("Chat_History", tables)
        self.assertIn("Store_Knowledge", tables)

    def test_cart_item_subtotal_calculation(self):
        item = CartItem(product_id="P1", name="سماعة بلوتوث", quantity=2, unit_price=350.5)
        self.assertEqual(item.subtotal, 701.0)

    def test_order_model_recalculate_total(self):
        order = OrderModel(
            store_order_id="SH-100",
            customer_phone="201012345678",
            cart_items=[CartItem(product_id="1", name="ساعة ذكية", quantity=2, unit_price=500.0)],
            total_amount=0.0,
        )
        self.assertEqual(order.recalculate_total(shipping_fee=50.0), 1050.0)

    def test_order_model_arabic_products_summary(self):
        order = OrderModel(
            store_order_id="SH-101",
            customer_phone="201012345678",
            cart_items=[
                CartItem(product_id="1", name="ساعة الترا", quantity=1, unit_price=900.0),
                CartItem(product_id="2", name="جراب سيليكون", quantity=2, unit_price=100.0),
            ],
            total_amount=1100.0,
        )
        summary = order.products_summary_arabic()
        self.assertIn("ساعة الترا (عدد 1)", summary)
        self.assertIn("جراب سيليكون (عدد 2)", summary)

    def test_database_transaction_rollback_on_error(self):
        repo = OrderRepository(self.db)
        repo.create(OrderModel(store_order_id="ORD-1", customer_phone="201011112222", cart_items=[], total_amount=100.0))
        try:
            with self.db.get_connection() as conn:
                conn.cursor().execute("INSERT INTO Orders (store_order_id) VALUES ('INVALID_ROW_MISSING_NOT_NULL')")
        except Exception:
            pass
        self.assertEqual(len(repo.list_orders()), 1)

    def test_order_to_dict_serialization(self):
        order = OrderModel(store_order_id="ORD-2", customer_phone="201011112222", cart_items=[], total_amount=250.0)
        d = order.to_dict()
        self.assertEqual(d["store_order_id"], "ORD-2")
        self.assertEqual(d["status"], "PENDING_CONTACT")


class TestOrderRepositoryModule(unittest.TestCase):
    """8 tests for app/db/repositories/order_repo.py"""

    def setUp(self):
        self.db = DatabaseManager("sqlite:///:memory:")
        self.db.init_schema()
        self.repo = OrderRepository(self.db)

    def tearDown(self):
        self.db.close()

    def _sample_order(self, store_id="SH-500", phone="201099887766") -> OrderModel:
        return OrderModel(
            store_order_id=store_id,
            customer_name="محمد سامح",
            customer_phone=phone,
            shipping_address="شبين الكوم، المنوفية",
            cart_items=[CartItem(product_id="P-10", name="كيبورد ميكانيكال", quantity=1, unit_price=1200.0)],
            total_amount=1250.0,
            platform="shopify",
        )

    def test_create_and_get_by_id(self):
        created = self.repo.create(self._sample_order())
        self.assertIsNotNone(created.id)
        fetched = self.repo.get_by_id(created.id)
        self.assertEqual(fetched.customer_name, "محمد سامح")
        self.assertEqual(fetched.status, OrderStatus.PENDING_CONTACT)

    def test_idempotent_create_on_duplicate_store_order_id(self):
        first = self.repo.create(self._sample_order("SH-DUP"))
        second = self.repo.create(self._sample_order("SH-DUP"))
        self.assertEqual(first.id, second.id)
        self.assertEqual(len(self.repo.list_orders()), 1)

    def test_get_active_order_by_phone(self):
        self.repo.create(self._sample_order("SH-1", "201012345678"))
        latest = self.repo.create(self._sample_order("SH-2", "201012345678"))
        found = self.repo.get_active_order_by_phone("201012345678")
        self.assertIsNotNone(found)
        self.assertEqual(found.id, latest.id)

    def test_update_status_transitions(self):
        order = self.repo.create(self._sample_order())
        updated = self.repo.update_status(order.id, OrderStatus.CONFIRMED, reminder_sent=True)
        self.assertEqual(updated.status, OrderStatus.CONFIRMED)
        self.assertTrue(updated.reminder_sent)

    def test_add_upsell_item_updates_cart_and_total(self):
        order = self.repo.create(self._sample_order())
        upsell = CartItem(product_id="UP-1", name="ماوس جيمنج", quantity=1, unit_price=300.0)
        updated = self.repo.add_upsell_item(order.id, upsell)
        self.assertEqual(len(updated.cart_items), 2)
        self.assertTrue(updated.cart_items[1].is_upsell)
        self.assertEqual(updated.total_amount, 1550.0)

    def test_update_shipping_address(self):
        order = self.repo.create(self._sample_order())
        updated = self.repo.update_shipping_address(order.id, "شارع الجلاء، شبين الكوم، المنوفية")
        self.assertEqual(updated.shipping_address, "شارع الجلاء، شبين الكوم، المنوفية")

    def test_get_by_id_raises_order_not_found(self):
        with self.assertRaises(OrderNotFoundError):
            self.repo.get_by_id(99999)

    def test_metrics_summary_aggregation(self):
        o1 = self.repo.create(self._sample_order("M-1", "201011111111"))
        o2 = self.repo.create(self._sample_order("M-2", "201022222222"))
        self.repo.update_status(o1.id, OrderStatus.CONFIRMED)
        self.repo.add_upsell_item(o1.id, CartItem("UP", "Upsell", 1, 200.0))
        self.repo.update_status(o2.id, OrderStatus.CANCELLED)
        metrics = self.repo.get_metrics_summary()
        self.assertEqual(metrics["total_orders"], 2)
        self.assertEqual(metrics["status_breakdown"]["CONFIRMED"], 1)
        self.assertEqual(metrics["confirmed_revenue"], 1450.0)
        self.assertEqual(metrics["upsell_orders_count"], 1)
        self.assertEqual(metrics["confirmation_rate_percent"], 50.0)


class TestChatRepositoryModule(unittest.TestCase):
    """6 tests for app/db/repositories/chat_repo.py"""

    def setUp(self):
        self.db = DatabaseManager("sqlite:///:memory:")
        self.db.init_schema()
        self.order_repo = OrderRepository(self.db)
        self.chat_repo = ChatRepository(self.db)
        self.order = self.order_repo.create(
            OrderModel(store_order_id="CH-1", customer_phone="201012345678", cart_items=[], total_amount=300.0)
        )

    def tearDown(self):
        self.db.close()

    def test_add_and_retrieve_text_message(self):
        self.chat_repo.add_message(self.order.id, SenderType.BOT, "أهلاً بك يا محمد، نأكد الأوردر؟")
        history = self.chat_repo.get_history_for_order(self.order.id)
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0].sender_type, SenderType.BOT)

    def test_add_voice_note_message_preserves_media_type(self):
        msg = self.chat_repo.add_message(
            self.order.id, SenderType.USER, "أيوه تمام العنوان صح", media_type="audio", external_message_id="WA-MSG-1"
        )
        self.assertEqual(msg.media_type, "audio")
        self.assertEqual(msg.external_message_id, "WA-MSG-1")

    def test_format_as_llm_transcript_marks_voice_notes(self):
        self.chat_repo.add_message(self.order.id, SenderType.BOT, "رسالة الترحيب")
        self.chat_repo.add_message(self.order.id, SenderType.USER, "تمام أكد الطلب", media_type="audio")
        transcript = self.chat_repo.format_as_llm_transcript(self.order.id)
        self.assertEqual(len(transcript), 2)
        self.assertEqual(transcript[0]["role"], "assistant")
        self.assertIn("[بصمة صوتية مفرغة]", transcript[1]["content"])

    def test_count_user_replies_only_counts_customer(self):
        self.chat_repo.add_message(self.order.id, SenderType.BOT, "ترحيب")
        self.chat_repo.add_message(self.order.id, SenderType.USER, "رد 1")
        self.chat_repo.add_message(self.order.id, SenderType.USER, "رد 2")
        self.assertEqual(self.chat_repo.count_user_replies(self.order.id), 2)

    def test_history_chronological_ordering(self):
        for i in range(5):
            self.chat_repo.add_message(self.order.id, SenderType.USER, f"رسالة {i}")
        history = self.chat_repo.get_history_for_order(self.order.id)
        self.assertEqual([h.message_text for h in history], [f"رسالة {i}" for i in range(5)])

    def test_cascade_delete_when_order_deleted(self):
        self.chat_repo.add_message(self.order.id, SenderType.USER, "تجربة")
        with self.db.get_connection() as conn:
            conn.cursor().execute("PRAGMA foreign_keys = ON;")
            conn.cursor().execute("DELETE FROM Orders WHERE id = ?", (self.order.id,))
        self.assertEqual(len(self.chat_repo.get_history_for_order(self.order.id)), 0)


class TestKnowledgeRepositoryModule(unittest.TestCase):
    """6 tests for app/db/repositories/knowledge_repo.py"""

    def setUp(self):
        self.db = DatabaseManager("sqlite:///:memory:")
        self.db.init_schema()
        self.repo = KnowledgeRepository(self.db)

    def tearDown(self):
        self.db.close()

    def test_upsert_creates_new_knowledge_entry(self):
        saved = self.repo.upsert(
            StoreKnowledgeModel(topic="مواعيد العمل", content="من 10 صباحاً حتى 10 مساءً", keywords=["مواعيد", "شغل"])
        )
        self.assertIsNotNone(saved.id)
        self.assertEqual(saved.topic, "مواعيد العمل")

    def test_upsert_updates_existing_topic_without_duplicating(self):
        self.repo.upsert(StoreKnowledgeModel(topic="الشحن", content="50 جنيه"))
        updated = self.repo.upsert(StoreKnowledgeModel(topic="الشحن", content="60 جنيه"))
        self.assertEqual(updated.content, "60 جنيه")
        self.assertEqual(len(self.repo.list_all()), 1)

    def test_seed_default_egyptian_store_policies(self):
        seeded = self.repo.seed_default_egyptian_store_policies()
        self.assertGreaterEqual(len(seeded), 4)

    def test_filter_knowledge_by_category(self):
        self.repo.seed_default_egyptian_store_policies()
        upsells = self.repo.list_all(category="upsell_catalog")
        self.assertEqual(len(upsells), 1)
        self.assertIn("unit_price", upsells[0].metadata)

    def test_get_by_id_raises_key_error_on_missing(self):
        with self.assertRaises(KeyError):
            self.repo.get_by_id(8888)

    def test_keywords_and_metadata_json_roundtrip(self):
        saved = self.repo.upsert(
            StoreKnowledgeModel(
                topic="ضمان الساعات",
                content="ضمان سنة كاملة",
                keywords=["ضمان", "ساعة", "استبدال"],
                metadata={"warranty_months": 12},
            )
        )
        self.assertEqual(saved.keywords, ["ضمان", "ساعة", "استبدال"])
        self.assertEqual(saved.metadata["warranty_months"], 12)


if __name__ == "__main__":
    unittest.main()
