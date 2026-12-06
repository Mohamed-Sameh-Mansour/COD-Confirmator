"""
Phase 2 Comprehensive Unit & Integration Test Suite.
Contains 6 to 8 tests for EACH file/module in Phase 2:
1. ShopifyOrderAdapter (6 tests)
2. WooCommerceOrderAdapter (6 tests)
3. CustomJSONOrderAdapter & StoreAdapterFactory (7 tests)
4. CSVOrderAdapter (6 tests)
5. OpenWAClient & OpenWASessionManager (8 tests)
6. OpenWAMediaHandler & AudioValidator & GroqWhisperSTTService (9 tests)
7. HybridRAGService (6 tests)
8. AgentToolkit & HybridAIAgentExecutor (8 tests)
Total Phase 2 Tests: 56 tests.
"""
import base64
import json
import unittest
import httpx
from app.core.config import Settings
from app.core.exceptions import (
    AudioTranscriptionError,
    OpenWAGatewayError,
    StorePayloadValidationError,
)
from app.db.session import DatabaseManager
from app.db.repositories.order_repo import OrderRepository
from app.db.repositories.chat_repo import ChatRepository
from app.db.repositories.knowledge_repo import KnowledgeRepository
from app.models.order import OrderModel, OrderStatus
from app.services.store_adapters.shopify_adapter import ShopifyOrderAdapter
from app.services.store_adapters.woocommerce_adapter import WooCommerceOrderAdapter
from app.services.store_adapters.custom_json_adapter import CustomJSONOrderAdapter
from app.services.store_adapters.csv_adapter import CSVOrderAdapter
from app.services.store_adapters.adapter_factory import StoreAdapterFactory
from app.services.openwa.client import OpenWAClient
from app.services.openwa.session_manager import OpenWASessionManager
from app.services.openwa.media_handler import OpenWAMediaHandler
from app.services.audio.audio_validator import AudioValidator
from app.services.audio.groq_stt import GroqWhisperSTTService
from app.services.ai_agent.rag_service import HybridRAGService
from app.services.ai_agent.tools import AgentToolkit
from app.services.ai_agent.agent_executor import HybridAIAgentExecutor


class TestShopifyAdapter(unittest.TestCase):
    """6 tests for app/services/store_adapters/shopify_adapter.py"""

    def setUp(self):
        self.adapter = ShopifyOrderAdapter()

    def test_valid_shopify_order_parsing(self):
        payload = {
            "id": 8899001,
            "total_price": "1450.00",
            "shipping_address": {
                "first_name": "أحمد",
                "last_name": "محمود",
                "phone": "01012345678",
                "address1": "15 شارع التحرير",
                "city": "الدقي",
                "province": "الجيزة",
            },
            "line_items": [
                {"product_id": 111, "title": "سماعة محيطية", "quantity": 1, "price": "1400.00"}
            ],
        }
        order = self.adapter.parse_order(payload)
        self.assertEqual(order.store_order_id, "SH-8899001")
        self.assertEqual(order.customer_phone, "201012345678")
        self.assertEqual(order.customer_name, "أحمد محمود")
        self.assertEqual(order.total_amount, 1450.0)
        self.assertEqual(order.platform, "shopify")

    def test_shopify_fallback_to_customer_phone(self):
        payload = {
            "order_number": 2050,
            "customer": {"first_name": "سارة", "phone": "+201122334455"},
            "line_items": [{"title": "باور بانك", "quantity": 2, "price": "300.00"}],
        }
        order = self.adapter.parse_order(payload)
        self.assertEqual(order.customer_phone, "201122334455")
        self.assertEqual(order.total_amount, 600.0)

    def test_shopify_missing_id_raises_error(self):
        with self.assertRaises(StorePayloadValidationError):
            self.adapter.parse_order({"phone": "01012345678", "line_items": [{"title": "X", "price": "10"}]})

    def test_shopify_missing_phone_raises_error(self):
        with self.assertRaises(StorePayloadValidationError):
            self.adapter.parse_order({"id": 123, "line_items": [{"title": "X", "price": "10"}]})

    def test_shopify_empty_line_items_raises_error(self):
        with self.assertRaises(StorePayloadValidationError):
            self.adapter.parse_order({"id": 123, "phone": "01012345678", "line_items": []})

    def test_shopify_non_dict_payload_raises_error(self):
        with self.assertRaises(StorePayloadValidationError):
            self.adapter.parse_order(["not", "a", "dict"])


class TestWooCommerceAdapter(unittest.TestCase):
    """6 tests for app/services/store_adapters/woocommerce_adapter.py"""

    def setUp(self):
        self.adapter = WooCommerceOrderAdapter()

    def test_valid_woocommerce_order_parsing(self):
        payload = {
            "id": 5012,
            "total": "890.00",
            "billing": {
                "first_name": "كريم",
                "last_name": "حسن",
                "phone": "01234567890",
                "address_1": "شارع البحر",
                "city": "طنطا",
                "state": "الغربية",
            },
            "line_items": [
                {"product_id": 77, "name": "ساعة ذكية برو", "quantity": 2, "total": "840.00"}
            ],
        }
        order = self.adapter.parse_order(payload)
        self.assertEqual(order.store_order_id, "WC-5012")
        self.assertEqual(order.customer_phone, "201234567890")
        self.assertEqual(order.cart_items[0].unit_price, 420.0)
        self.assertEqual(order.total_amount, 890.0)

    def test_woocommerce_unit_price_direct_field(self):
        payload = {
            "id": 5013,
            "billing": {"phone": "01512345678"},
            "line_items": [{"name": "شاحن سريع", "quantity": 1, "price": 250.0}],
        }
        order = self.adapter.parse_order(payload)
        self.assertEqual(order.total_amount, 250.0)

    def test_woocommerce_missing_id_raises_error(self):
        with self.assertRaises(StorePayloadValidationError):
            self.adapter.parse_order({"billing": {"phone": "01012345678"}})

    def test_woocommerce_missing_phone_raises_error(self):
        with self.assertRaises(StorePayloadValidationError):
            self.adapter.parse_order({"id": 99, "billing": {}, "line_items": [{"name": "A"}]})

    def test_woocommerce_missing_line_items_raises_error(self):
        with self.assertRaises(StorePayloadValidationError):
            self.adapter.parse_order({"id": 99, "billing": {"phone": "01012345678"}, "line_items": []})

    def test_woocommerce_non_dict_raises_error(self):
        with self.assertRaises(StorePayloadValidationError):
            self.adapter.parse_order("invalid")


class TestCustomJSONAndFactory(unittest.TestCase):
    """7 tests for custom_json_adapter.py and adapter_factory.py"""

    def test_custom_json_single_order_with_cart_items(self):
        payload = {
            "store_order_id": "CUST-900",
            "customer_name": "محمد سامح",
            "customer_phone": "01099887766",
            "shipping_address": "شبين الكوم، المنوفية",
            "cart_items": [{"product_id": "P1", "name": "مايك احترافي", "quantity": 1, "unit_price": 950.0}],
            "shipping_fee": 50.0,
        }
        orders = StoreAdapterFactory.ingest_payload(payload, platform="custom_json")
        self.assertEqual(len(orders), 1)
        self.assertEqual(orders[0].total_amount, 1000.0)

    def test_custom_json_shorthand_product_name(self):
        payload = {
            "store_order_id": "CUST-901",
            "customer_phone": "01011223344",
            "product_name": "حامل لابتوب ألومنيوم",
            "unit_price": 400.0,
            "quantity": 2,
        }
        orders = StoreAdapterFactory.ingest_payload(payload)
        self.assertEqual(orders[0].total_amount, 800.0)

    def test_custom_json_batch_list_ingestion(self):
        batch = [
            {"store_order_id": "B-1", "customer_phone": "01011112222", "product_name": "منتج 1", "unit_price": 100},
            {"store_order_id": "B-2", "customer_phone": "01033334444", "product_name": "منتج 2", "unit_price": 200},
        ]
        orders = StoreAdapterFactory.ingest_payload(batch)
        self.assertEqual(len(orders), 2)

    def test_auto_detect_shopify_vs_woocommerce(self):
        sh_adapter = StoreAdapterFactory.get_adapter(payload={"id": 1, "line_items": [], "shipping_address": {}})
        wc_adapter = StoreAdapterFactory.get_adapter(payload={"id": 1, "line_items": [], "billing": {}})
        self.assertEqual(sh_adapter.platform_name, "shopify")
        self.assertEqual(wc_adapter.platform_name, "woocommerce")

    def test_unsupported_platform_raises_error(self):
        with self.assertRaises(StorePayloadValidationError):
            StoreAdapterFactory.get_adapter(platform="magento_unknown")

    def test_custom_json_empty_batch_raises_error(self):
        with self.assertRaises(StorePayloadValidationError):
            StoreAdapterFactory.ingest_payload([], platform="custom_json")

    def test_custom_json_missing_phone_raises_error(self):
        with self.assertRaises(StorePayloadValidationError):
            StoreAdapterFactory.ingest_payload({"store_order_id": "X-1", "product_name": "Test"})


class TestCSVAdapter(unittest.TestCase):
    """6 tests for app/services/store_adapters/csv_adapter.py"""

    def setUp(self):
        self.adapter = CSVOrderAdapter()

    def test_parse_english_headers_csv_batch(self):
        csv_text = (
            "store_order_id,customer_name,customer_phone,shipping_address,product_name,quantity,unit_price,total_amount\n"
            "CSV-101,محمد سامح,01012345678,شبين الكوم المنوفية,كيبورد ميكانيكال,1,1200,1250\n"
            "CSV-102,أحمد علي,01123456789,مدينة نصر القاهرة,ماوس وايرلس,2,300,650\n"
        )
        orders = self.adapter.parse_batch(csv_text)
        self.assertEqual(len(orders), 2)
        self.assertEqual(orders[0].customer_phone, "201012345678")
        self.assertEqual(orders[1].total_amount, 650.0)

    def test_parse_arabic_headers_csv_batch_with_bom(self):
        csv_bytes = (
            "\ufeffرقم الطلب,اسم العميل,رقم الهاتف,العنوان,المنتج,الكمية,السعر\n"
            "AR-201,محمود حسن,01234567890,الإسكندرية سموحة,سماعة بلوتوث,1,550\n"
        ).encode("utf-8")
        orders = self.adapter.parse_batch(csv_bytes)
        self.assertEqual(len(orders), 1)
        self.assertEqual(orders[0].store_order_id, "AR-201")
        self.assertEqual(orders[0].total_amount, 550.0)

    def test_csv_empty_string_raises_error(self):
        with self.assertRaises(StorePayloadValidationError):
            self.adapter.parse_batch("   ")

    def test_csv_missing_phone_column_raises_error(self):
        csv_text = "store_order_id,customer_name,product_name\nCSV-99,Test,Item\n"
        with self.assertRaises(StorePayloadValidationError):
            self.adapter.parse_batch(csv_text)

    def test_csv_invalid_numeric_price_raises_error(self):
        csv_text = "store_order_id,customer_phone,product_name,unit_price\nCSV-99,01012345678,Item,NOT_A_NUMBER\n"
        with self.assertRaises(StorePayloadValidationError):
            self.adapter.parse_batch(csv_text)

    def test_csv_skips_blank_trailing_lines(self):
        csv_text = (
            "store_order_id,customer_phone,product_name,unit_price\n"
            "CSV-105,01012345678,Item,300\n"
            ",,,\n"
        )
        orders = self.adapter.parse_batch(csv_text)
        self.assertEqual(len(orders), 1)


class TestOpenWAClientAndSessionManager(unittest.TestCase):
    """8 tests for app/services/openwa/client.py & session_manager.py"""

    def test_welcome_message_matches_pdf_arabic_template(self):
        order = OrderModel(
            store_order_id="ORD-77",
            customer_name="محمد سامح",
            customer_phone="201012345678",
            shipping_address="شبين الكوم، المنوفية",
            cart_items=[],
            total_amount=950.0,
        )
        msg = OpenWAClient.build_welcome_message(order, store_name="متجر تك")
        self.assertIn("أهلاً بك يا محمد سامح", msg)
        self.assertIn("هل العنوان الحالي صحيح؟", msg)

    def test_anti_ghosting_reminder_template(self):
        order = OrderModel(
            store_order_id="ORD-78",
            customer_name="أحمد",
            customer_phone="201012345678",
            shipping_address="القاهرة",
            cart_items=[],
            total_amount=400.0,
        )
        rem = OpenWAClient.build_anti_ghosting_reminder(order)
        self.assertIn("بنفكرك بخصوص أوردر", rem)

    def test_send_text_message_in_mock_mode(self):
        cfg = Settings(OPENWA_MOCK_MODE=True, OPENWA_ENGINE_TYPE="baileys")
        client = OpenWAClient(config=cfg)
        res = client.send_text_message("01012345678", "أهلاً بك")
        self.assertEqual(res["status"], "mock_sent")
        self.assertEqual(res["chatId"], "201012345678@c.us")
        self.assertEqual(res["engine"], "baileys")

    def test_send_text_message_via_httpx_mock_transport(self):
        seen_paths = []

        def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.headers.get("X-API-Key"), "real_key_123")
            if request.method == "GET":  # session lookup by name -> real OpenWA session id
                return httpx.Response(200, json=[{"id": "uuid-777", "name": "cod-confirmator-session"}])
            seen_paths.append(request.url.path)
            body = json.loads(request.content.decode())
            self.assertEqual(body["chatId"], "201012345678@c.us")
            self.assertNotIn("simulateTyping", body)  # not part of OpenWA's SendTextMessageDto (would be rejected)
            return httpx.Response(200, json={"status": "sent", "messageId": "wa-999"})

        cfg = Settings(OPENWA_MOCK_MODE=False, OPENWA_API_KEY="real_key_123")
        client = OpenWAClient(config=cfg, transport=httpx.MockTransport(handler))
        res = client.send_text_message("01012345678", "تجربة إرسال حقيقي")
        self.assertEqual(res["messageId"], "wa-999")
        self.assertEqual(seen_paths, ["/api/sessions/uuid-777/messages/send-text"])

    def test_send_text_message_raises_on_http_500(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(500, text="Internal Engine Error")

        cfg = Settings(OPENWA_MOCK_MODE=False)
        client = OpenWAClient(config=cfg, transport=httpx.MockTransport(handler))
        with self.assertRaises(OpenWAGatewayError):
            client.send_text_message("01012345678", "رسالة")

    def test_session_manager_engine_profiles_whatsapp_web_vs_baileys(self):
        mgr_wweb = OpenWASessionManager(Settings(OPENWA_ENGINE_TYPE="whatsapp-web.js"))
        mgr_baileys = OpenWASessionManager(Settings(OPENWA_ENGINE_TYPE="baileys"))
        self.assertIn("300-500 MB", mgr_wweb.get_engine_profile_info()["estimated_ram_mb"])
        self.assertIn("30-80 MB", mgr_baileys.get_engine_profile_info()["estimated_ram_mb"])

    def test_session_manager_register_webhook_with_group_filter(self):
        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "GET":
                if request.url.path == "/api/sessions":
                    return httpx.Response(200, json=[{"id": "uuid-777", "name": "cod-confirmator-session"}])
                return httpx.Response(200, json=[])  # no webhooks registered yet
            self.assertEqual(request.url.path, "/api/sessions/uuid-777/webhooks")
            body = json.loads(request.content.decode())
            self.assertIn("filters", body)
            return httpx.Response(201, json={"id": "wh-1", "url": body["url"]})

        cfg = Settings(OPENWA_MOCK_MODE=False)
        mgr = OpenWASessionManager(config=cfg, transport=httpx.MockTransport(handler))
        res = mgr.register_webhook("https://my-api.com/api/whatsapp/incoming")
        self.assertEqual(res["id"], "wh-1")

    def test_session_manager_get_qr_code(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"qr": "data:image/png;base64,AAA"})

        cfg = Settings(OPENWA_MOCK_MODE=False)
        mgr = OpenWASessionManager(config=cfg, transport=httpx.MockTransport(handler))
        qr = mgr.get_qr_code()
        self.assertIn("qr", qr)


    def test_create_or_start_session_creates_missing_session_with_name_only_then_starts_it(self):
        calls = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append((request.method, request.url.path))
            if request.method == "GET":
                return httpx.Response(200, json=[])
            if request.url.path == "/api/sessions":
                self.assertEqual(json.loads(request.content.decode()), {"name": "cod-confirmator-session"})
                return httpx.Response(201, json={"id": "uuid-1", "name": "cod-confirmator-session", "status": "created"})
            return httpx.Response(200, json={"id": "uuid-1", "status": "starting"})

        cfg = Settings(OPENWA_MOCK_MODE=False)
        mgr = OpenWASessionManager(config=cfg, transport=httpx.MockTransport(handler))
        res = mgr.create_or_start_session()
        self.assertEqual(res["status"], "starting")
        self.assertEqual(
            calls,
            [("GET", "/api/sessions"), ("POST", "/api/sessions"), ("POST", "/api/sessions/uuid-1/start")],
        )

    def test_create_or_start_session_reuses_existing_session(self):
        calls = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append((request.method, request.url.path))
            if request.method == "GET":
                return httpx.Response(200, json=[{"id": "uuid-9", "name": "cod-confirmator-session"}])
            return httpx.Response(200, json={"id": "uuid-9", "status": "starting"})

        mgr = OpenWASessionManager(config=Settings(OPENWA_MOCK_MODE=False), transport=httpx.MockTransport(handler))
        mgr.create_or_start_session()
        self.assertEqual(calls, [("GET", "/api/sessions"), ("POST", "/api/sessions/uuid-9/start")])

    def test_start_session_already_started_is_not_an_error(self):
        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "GET":
                return httpx.Response(200, json=[{"id": "uuid-9", "name": "cod-confirmator-session"}])
            return httpx.Response(409, json={"message": "Session already started"})

        mgr = OpenWASessionManager(config=Settings(OPENWA_MOCK_MODE=False), transport=httpx.MockTransport(handler))
        self.assertEqual(mgr.create_or_start_session()["status"], "already_started")

    def test_create_session_failure_surfaces_openwa_error(self):
        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "GET":
                return httpx.Response(200, json=[])
            return httpx.Response(400, json={"message": "Bad Request"})

        mgr = OpenWASessionManager(config=Settings(OPENWA_MOCK_MODE=False), transport=httpx.MockTransport(handler))
        with self.assertRaises(OpenWAGatewayError):
            mgr.create_or_start_session()

    def test_register_webhook_retries_without_filters_if_rejected(self):
        bodies = []

        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "GET":
                if request.url.path == "/api/sessions":
                    return httpx.Response(200, json=[{"id": "uuid-7", "name": "cod-confirmator-session"}])
                return httpx.Response(200, json=[])
            body = json.loads(request.content.decode())
            bodies.append(body)
            if "filters" in body:
                return httpx.Response(400, json={"message": "Bad Request"})
            return httpx.Response(201, json={"id": "wh-2"})

        mgr = OpenWASessionManager(config=Settings(OPENWA_MOCK_MODE=False), transport=httpx.MockTransport(handler))
        res = mgr.register_webhook("http://cod-api:8000/api/whatsapp/incoming")
        self.assertEqual(res["id"], "wh-2")
        self.assertEqual(len(bodies), 2)
        self.assertNotIn("filters", bodies[1])

    def test_register_webhook_is_idempotent(self):
        posts = []

        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "GET":
                if request.url.path == "/api/sessions":
                    return httpx.Response(200, json=[{"id": "uuid-7", "name": "cod-confirmator-session"}])
                return httpx.Response(200, json=[{"id": "wh-old", "url": "http://cod-api:8000/api/whatsapp/incoming"}])
            posts.append(request.url.path)
            return httpx.Response(201, json={"id": "wh-new"})

        mgr = OpenWASessionManager(config=Settings(OPENWA_MOCK_MODE=False), transport=httpx.MockTransport(handler))
        res = mgr.register_webhook("http://cod-api:8000/api/whatsapp/incoming")
        self.assertEqual(res["status"], "already_registered")
        self.assertEqual(posts, [])


    def test_lid_sender_is_resolved_to_the_real_phone_number(self):
        calls = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request.url.path)
            if request.url.path == "/api/sessions":
                return httpx.Response(200, json=[{"id": "uuid-7", "name": "cod-confirmator-session"}])
            self.assertEqual(request.url.path, "/api/sessions/uuid-7/contacts/178932649328678@lid/phone")
            return httpx.Response(200, json={"contactId": "178932649328678@lid", "phone": "201554503762"})

        client = OpenWAClient(config=Settings(OPENWA_MOCK_MODE=False), transport=httpx.MockTransport(handler))
        self.assertEqual(client.resolve_customer_phone("178932649328678@lid"), "201554503762")
        self.assertEqual(client.resolve_customer_phone("178932649328678@lid"), "201554503762")  # cached
        self.assertEqual(sum(1 for c in calls if c.endswith("/phone")), 1)

    def test_regular_c_us_sender_needs_no_lookup(self):
        def handler(request: httpx.Request) -> httpx.Response:
            raise AssertionError("no HTTP call expected for a normal phone chat id")

        client = OpenWAClient(config=Settings(OPENWA_MOCK_MODE=False), transport=httpx.MockTransport(handler))
        self.assertEqual(client.resolve_customer_phone("201012345678@c.us"), "201012345678")

    def test_unresolvable_lid_is_rejected_with_a_clear_error(self):
        from app.core.exceptions import StorePayloadValidationError

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/api/sessions":
                return httpx.Response(200, json=[{"id": "uuid-7", "name": "cod-confirmator-session"}])
            return httpx.Response(200, json={"contactId": "999@lid", "phone": None})

        client = OpenWAClient(config=Settings(OPENWA_MOCK_MODE=False), transport=httpx.MockTransport(handler))
        with self.assertRaises(StorePayloadValidationError):
            client.resolve_customer_phone("999@lid")

    def test_lid_lookup_http_error_is_rejected_not_crashed(self):
        from app.core.exceptions import StorePayloadValidationError

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/api/sessions":
                return httpx.Response(200, json=[{"id": "uuid-7", "name": "cod-confirmator-session"}])
            return httpx.Response(404, json={"message": "Not found"})

        client = OpenWAClient(config=Settings(OPENWA_MOCK_MODE=False), transport=httpx.MockTransport(handler))
        with self.assertRaises(StorePayloadValidationError):
            client.resolve_customer_phone("999@lid")


class TestMediaAndGroqAudioSTT(unittest.TestCase):
    """9 tests for media_handler.py, audio_validator.py, and groq_stt.py"""

    def test_is_voice_message_detects_ptt_and_audio_mime(self):
        handler = OpenWAMediaHandler()
        self.assertTrue(handler.is_voice_message({"type": "ptt"}))
        self.assertTrue(handler.is_voice_message({"type": "chat", "mimeType": "audio/ogg; codecs=opus"}))
        self.assertFalse(handler.is_voice_message({"type": "chat", "body": "نص عادي"}))

    def test_extract_audio_bytes_from_inline_base64(self):
        handler = OpenWAMediaHandler()
        fake_ogg = b"OggS_fake_voice_note_bytes_payload_123456"
        b64 = base64.b64encode(fake_ogg).decode()
        raw, fname = handler.extract_audio_bytes({"type": "ptt", "mediaBase64": b64, "mimeType": "audio/ogg"})
        self.assertEqual(raw, fake_ogg)
        self.assertEqual(fname, "voice_note.ogg")

    def test_extract_audio_bytes_from_remote_media_url(self):
        fake_mp3 = b"ID3_fake_mp3_voice_note_content_bytes_987654"
        def transport_fn(req: httpx.Request) -> httpx.Response:
            return httpx.Response(200, content=fake_mp3)

        handler = OpenWAMediaHandler(transport=httpx.MockTransport(transport_fn))
        raw, fname = handler.extract_audio_bytes({"type": "audio", "mediaUrl": "http://localhost:2785/media/1", "mimeType": "audio/mpeg"})
        self.assertEqual(raw, fake_mp3)
        self.assertEqual(fname, "voice_note.mp3")

    def test_audio_validator_rejects_empty_bytes(self):
        with self.assertRaises(AudioTranscriptionError):
            AudioValidator.validate_audio(b"short", "voice.ogg")

    def test_audio_validator_rejects_unsupported_extension(self):
        with self.assertRaises(AudioTranscriptionError):
            AudioValidator.validate_audio(b"A" * 100, "malware.exe")

    def test_groq_stt_simulation_mode_when_no_api_key(self):
        cfg = Settings(GROQ_API_KEY="")
        stt = GroqWhisperSTTService(config=cfg)
        text = stt.transcribe_voice_note(b"OggS" + b"1" * 64, "voice_note.ogg", simulated_text="أيوه العنوان صح")
        self.assertEqual(text, "أيوه العنوان صح")

    def test_groq_stt_real_api_call_via_mock_transport(self):
        def handler(req: httpx.Request) -> httpx.Response:
            self.assertIn("Bearer gsk_test_123", req.headers.get("Authorization", ""))
            return httpx.Response(200, json={"text": "تمام يا فندم أكد الأوردر على عنوان شبين الكوم"})

        cfg = Settings(GROQ_API_KEY="gsk_test_123")
        stt = GroqWhisperSTTService(config=cfg, transport=httpx.MockTransport(handler))
        text = stt.transcribe_voice_note(b"OggS" + b"1" * 64, "voice_note.ogg")
        self.assertIn("شبين الكوم", text)

    def test_groq_stt_raises_on_http_error(self):
        def handler(req: httpx.Request) -> httpx.Response:
            return httpx.Response(401, text="Invalid API Key")

        cfg = Settings(GROQ_API_KEY="bad_key")
        stt = GroqWhisperSTTService(config=cfg, transport=httpx.MockTransport(handler))
        with self.assertRaises(AudioTranscriptionError):
            stt.transcribe_voice_note(b"OggS" + b"1" * 64, "voice_note.ogg")

    def test_groq_stt_raises_on_empty_transcription_response(self):
        def handler(req: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"text": "   "})

        cfg = Settings(GROQ_API_KEY="gsk_test_123")
        stt = GroqWhisperSTTService(config=cfg, transport=httpx.MockTransport(handler))
        with self.assertRaises(AudioTranscriptionError):
            stt.transcribe_voice_note(b"OggS" + b"1" * 64, "voice_note.ogg")


class TestHybridRAGService(unittest.TestCase):
    """6 tests for app/services/ai_agent/rag_service.py"""

    def setUp(self):
        self.db = DatabaseManager("sqlite:///:memory:")
        self.db.init_schema()
        self.k_repo = KnowledgeRepository(self.db)
        self.k_repo.seed_default_egyptian_store_policies()
        self.rag = HybridRAGService(self.k_repo)

    def tearDown(self):
        self.db.close()

    def test_arabic_normalization_handles_alef_and_teh_marbuta(self):
        norm = HybridRAGService.normalize_arabic("الإسكندرية والمنوفيه وأسيوط")
        self.assertIn("الاسكندريه", norm)
        self.assertIn("والمنوفيه", norm)

    def test_retrieve_shipping_policy_for_egyptian_dialect_question(self):
        results = self.rag.search("هو الشحن للمنوفية بكام وبيوصل في كام يوم؟")
        self.assertGreaterEqual(len(results), 1)
        self.assertIn("الشحن", results[0]["topic"])

    def test_retrieve_return_and_exchange_policy(self):
        results = self.rag.search("لو المنتج فيه عيب أو عايز أعمل استرجاع خلال 14 يوم ينفع؟")
        self.assertGreaterEqual(len(results), 1)
        self.assertIn("الاستبدال", results[0]["topic"])

    def test_retrieve_payment_methods_policy(self):
        results = self.rag.search("متاح الدفع انستا باي أو فودافون كاش عند الاستلام؟")
        self.assertGreaterEqual(len(results), 1)
        self.assertIn("الدفع", results[0]["topic"])

    def test_retrieve_upsell_catalog_offer(self):
        results = self.rag.search("إيه تفاصيل عرض الإضافة والخصم على الباور بانك؟")
        self.assertGreaterEqual(len(results), 1)
        self.assertEqual(results[0]["category"], "upsell_catalog")

    def test_empty_query_returns_empty_list(self):
        self.assertEqual(self.rag.search("   "), [])


class TestAgentToolkitAndExecutor(unittest.TestCase):
    """8 tests for app/services/ai_agent/tools.py and agent_executor.py"""

    def setUp(self):
        self.db = DatabaseManager("sqlite:///:memory:")
        self.db.init_schema()
        self.order_repo = OrderRepository(self.db)
        self.chat_repo = ChatRepository(self.db)
        self.knowledge_repo = KnowledgeRepository(self.db)
        self.knowledge_repo.seed_default_egyptian_store_policies()
        self.order = self.order_repo.create(
            OrderModel(
                store_order_id="AG-100",
                customer_name="محمد سامح",
                customer_phone="201012345678",
                shipping_address="شبين الكوم، المنوفية",
                cart_items=[],
                total_amount=800.0,
            )
        )
        self.executor = HybridAIAgentExecutor(
            config=Settings(GEMINI_API_KEY="", GROQ_API_KEY=""),
            order_repo=self.order_repo,
            chat_repo=self.chat_repo,
            knowledge_repo=self.knowledge_repo,
        )

    def tearDown(self):
        self.db.close()

    def test_agent_confirms_order_on_egyptian_affirmation(self):
        res = self.executor.process_customer_turn(self.order.id, "أيوه تمام العنوان مظبوط أكد الأوردر")
        self.assertEqual(res["order_status"], "CONFIRMED")
        self.assertIsNotNone(res["tool_executed"])
        self.assertEqual(res["tool_executed"]["tool"], "confirm_order")

    def test_agent_updates_address_and_confirms(self):
        res = self.executor.process_customer_turn(
            self.order.id, "أيوه تمام بس العنوان الجديد شارع جمال عبد الناصر برج النور شبين الكوم المنوفية"
        )
        self.assertEqual(res["order_status"], "CONFIRMED")
        updated = self.order_repo.get_by_id(self.order.id)
        self.assertIn("جمال عبد الناصر", updated.shipping_address)

    def test_agent_cancels_order_when_customer_withdraws(self):
        res = self.executor.process_customer_turn(self.order.id, "معلش الغي الطلب مش عايزه دلوقتي")
        self.assertEqual(res["order_status"], "CANCELLED")
        self.assertEqual(res["tool_executed"]["tool"], "cancel_order")

    def test_agent_executes_upsell_product_and_increments_total(self):
        res = self.executor.process_customer_turn(self.order.id, "موافق ضيف العرض بتاع الباور بانك للأوردر")
        self.assertEqual(res["order_status"], "CONFIRMED")
        self.assertEqual(res["tool_executed"]["tool"], "upsell_product")
        self.assertEqual(res["total_amount"], 999.0)

    def test_agent_answers_shipping_question_from_rag_without_premature_close(self):
        res = self.executor.process_customer_turn(self.order.id, "بكام مصاريف الشحن للمنوفية وهل فيه معاينة؟")
        self.assertIsNone(res["tool_executed"])
        self.assertIn("65 جنيه", res["reply_text"])
        self.assertGreaterEqual(len(res["rag_matches"]), 1)

    def test_agent_uses_gemini_primary_when_configured(self):
        def gemini_mock(req: httpx.Request) -> httpx.Response:
            reply_json = json.dumps({
                "thought": "Gemini confirmed order",
                "tool_call": {"name": "confirm_order", "arguments": {"updated_address": None}},
                "reply_text": "تم التأكيد بواسطة Gemini 2.5 Flash!",
            })
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": reply_json}]}}]})

        exec_gemini = HybridAIAgentExecutor(
            config=Settings(GEMINI_API_KEY="AIza_fake_key", GROQ_API_KEY=""),
            order_repo=self.order_repo,
            chat_repo=self.chat_repo,
            knowledge_repo=self.knowledge_repo,
            transport=httpx.MockTransport(gemini_mock),
        )
        res = exec_gemini.process_customer_turn(self.order.id, "تمام أكد")
        self.assertIn("gemini", res["provider"])
        self.assertEqual(res["order_status"], "CONFIRMED")

    def test_agent_falls_back_to_groq_when_gemini_rate_limited(self):
        def hybrid_mock(req: httpx.Request) -> httpx.Response:
            if "generativelanguage.googleapis.com" in str(req.url):
                return httpx.Response(429, text="Quota Exceeded")
            reply_json = json.dumps({
                "thought": "Groq fallback confirmed order",
                "tool_call": {"name": "confirm_order", "arguments": {}},
                "reply_text": "تم التأكيد عبر Groq Llama-3.3 بنجاح!",
            })
            return httpx.Response(200, json={"choices": [{"message": {"content": reply_json}}]})

        exec_hybrid = HybridAIAgentExecutor(
            config=Settings(GEMINI_API_KEY="AIza_rate_limited", GROQ_API_KEY="gsk_fallback_key"),
            order_repo=self.order_repo,
            chat_repo=self.chat_repo,
            knowledge_repo=self.knowledge_repo,
            transport=httpx.MockTransport(hybrid_mock),
        )
        res = exec_hybrid.process_customer_turn(self.order.id, "تمام")
        self.assertIn("groq", res["provider"])
        self.assertEqual(res["order_status"], "CONFIRMED")

    def test_conversation_history_persisted_for_both_user_and_bot(self):
        self.executor.process_customer_turn(self.order.id, "كام يوم الشحن؟")
        history = self.chat_repo.get_history_for_order(self.order.id)
        self.assertEqual(len(history), 2)
        self.assertEqual(history[0].sender_type.value, "user")
        self.assertEqual(history[1].sender_type.value, "bot")


if __name__ == "__main__":
    unittest.main()
