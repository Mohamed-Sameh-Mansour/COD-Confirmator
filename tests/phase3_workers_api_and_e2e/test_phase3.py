"""
Phase 3 Comprehensive Test Suite (Workers, FastAPI Webhooks, Beautiful UI Dashboard & Full End-to-End Lifecycle).
Contains 6 to 8 tests for EACH module in Phase 3:
1. app/workers/celery_app.py & throttle_tasks.py (8 tests)
2. app/workers/anti_ghosting_tasks.py & fallback_tasks.py (8 tests)
3. app/api/v1/endpoints/store_webhooks.py (8 tests)
4. app/api/v1/endpoints/whatsapp_webhooks.py (8 tests)
5. app/api/v1/endpoints/orders_admin.py & health.py (7 tests)
6. app/main.py & Full End-to-End COD Pipeline Scenarios (7 tests)
Total Phase 3 Tests: 46 tests.
"""
import base64
from datetime import datetime, timedelta, timezone
import json
import unittest
from fastapi.testclient import TestClient
from app.api.deps import ServiceContainer, get_container
from app.core.config import Settings
from app.core.security import compute_hmac_sha256_base64, compute_hmac_sha256_hex
from app.db.session import DatabaseManager
from app.main import create_app
from app.models.order import OrderModel, OrderStatus
from app.workers.celery_app import LocalTaskQueue, get_celery_or_local_app


def build_isolated_test_client(**cfg_overrides):
    defaults = {
        "OPENWA_MOCK_MODE": True,
        "DEV_MODE_SKIP_SIGNATURE": True,
        "GEMINI_API_KEY": "",
        "GROQ_API_KEY": "",
        "HOURLY_WARMUP_MESSAGE_LIMIT": 20,
        "THROTTLE_MIN_DELAY_SECONDS": 15,
        "THROTTLE_MAX_DELAY_SECONDS": 30,
        "ANTI_GHOSTING_HOURS": 6.0,
        "FALLBACK_MANUAL_CALL_HOURS": 24.0,
        # These legacy pipeline tests assume every order is confirmed over WhatsApp, so HIGH-risk
        # manual-call routing is switched off here. Risk routing is covered in tests/phase4_risk_scoring.
        "RISK_MEDIUM_THRESHOLD": 100,
        "RISK_HIGH_THRESHOLD": 101,
    }
    defaults.update(cfg_overrides)
    cfg = Settings(**defaults)
    db = DatabaseManager("sqlite:///:memory:")
    db.init_schema()
    svc = ServiceContainer(cfg=cfg, db=db)
    svc.knowledge_repo.seed_default_egyptian_store_policies()

    app = create_app()
    app.dependency_overrides[get_container] = lambda: svc
    return TestClient(app), svc, db


class TestQueueAndThrottleWorker(unittest.TestCase):
    """8 tests for app/workers/celery_app.py and app/workers/throttle_tasks.py"""

    def setUp(self):
        self.client, self.svc, self.db = build_isolated_test_client(HOURLY_WARMUP_MESSAGE_LIMIT=3)

    def tearDown(self):
        self.db.close()

    def test_local_task_queue_registers_and_executes_task(self):
        q = LocalTaskQueue()
        q.register_task("add_numbers", lambda x, y: x + y)
        rec = q.enqueue("add_numbers", args=(10, 25), countdown_seconds=18)
        self.assertEqual(rec["status"], "COMPLETED")
        self.assertEqual(rec["result"], 35)
        self.assertEqual(rec["countdown_seconds"], 18)

    def test_get_celery_or_local_app_returns_local_queue_in_auto_mode(self):
        q = get_celery_or_local_app(Settings(QUEUE_MODE="local"))
        self.assertIsInstance(q, LocalTaskQueue)

    def test_throttle_jitter_within_15_to_30_seconds_bounds(self):
        delay_pos_0 = self.svc.throttle_worker.compute_jitter_delay(queue_position=0)
        self.assertGreaterEqual(delay_pos_0, 15)
        self.assertLessEqual(delay_pos_0, 30)

    def test_throttle_jitter_scales_with_queue_position(self):
        delay_pos_2 = self.svc.throttle_worker.compute_jitter_delay(queue_position=2)
        self.assertGreaterEqual(delay_pos_2, 45)
        self.assertLessEqual(delay_pos_2, 90)

    def test_dispatch_welcome_message_transitions_order_to_awaiting_reply(self):
        order = self.svc.order_repo.create(
            OrderModel(store_order_id="TH-1", customer_phone="201012345678", cart_items=[], total_amount=500.0)
        )
        res = self.svc.throttle_worker.dispatch_welcome_message(order.id)
        self.assertEqual(res["status"], "SENT")
        self.assertEqual(res["order_status"], "AWAITING_REPLY")

    def test_hourly_warmup_rate_limit_defers_excess_messages(self):
        now = datetime.now(timezone.utc)
        for i in range(3):
            o = self.svc.order_repo.create(
                OrderModel(store_order_id=f"TH-LIM-{i}", customer_phone=f"20101234567{i}", cart_items=[], total_amount=300.0)
            )
            res = self.svc.throttle_worker.dispatch_welcome_message(o.id, now=now)
            self.assertEqual(res["status"], "SENT")

        # 4th message in the same hour exceeds HOURLY_WARMUP_MESSAGE_LIMIT=3
        o4 = self.svc.order_repo.create(
            OrderModel(store_order_id="TH-LIM-4", customer_phone="201099999999", cart_items=[], total_amount=300.0)
        )
        res4 = self.svc.throttle_worker.dispatch_welcome_message(o4.id, now=now)
        self.assertEqual(res4["status"], "DEFERRED_RATE_LIMIT")
        self.assertGreaterEqual(res4["scheduled_delay_seconds"], 3615)

    def test_hourly_window_resets_after_60_minutes(self):
        t0 = datetime.now(timezone.utc)
        for i in range(3):
            o = self.svc.order_repo.create(
                OrderModel(store_order_id=f"TH-W-{i}", customer_phone=f"20101234560{i}", cart_items=[], total_amount=200.0)
            )
            self.svc.throttle_worker.dispatch_welcome_message(o.id, now=t0)

        t_plus_61m = t0 + timedelta(minutes=61)
        self.assertTrue(self.svc.throttle_worker.can_send_now(now=t_plus_61m))

    def test_welcome_message_recorded_in_chat_history(self):
        o = self.svc.order_repo.create(
            OrderModel(store_order_id="TH-HIST", customer_phone="201012345678", cart_items=[], total_amount=450.0)
        )
        self.svc.throttle_worker.dispatch_welcome_message(o.id)
        msgs = self.svc.chat_repo.get_history_for_order(o.id)
        self.assertEqual(len(msgs), 1)
        self.assertIn("هل العنوان الحالي صحيح؟", msgs[0].message_text)


class TestAntiGhostingAndFallbackWorkers(unittest.TestCase):
    """8 tests for app/workers/anti_ghosting_tasks.py and app/workers/fallback_tasks.py"""

    def setUp(self):
        self.client, self.svc, self.db = build_isolated_test_client()

    def tearDown(self):
        self.db.close()

    def test_anti_ghosting_sends_reminder_after_6_hours_of_silence(self):
        order = self.svc.order_repo.create(
            OrderModel(store_order_id="AG-6H", customer_phone="201012345678", cart_items=[], total_amount=600.0)
        )
        future_7h = datetime.now(timezone.utc) + timedelta(hours=7)
        reminded = self.svc.anti_ghosting_worker.run_sweep(reference_time=future_7h)
        self.assertEqual(len(reminded), 1)
        self.assertTrue(self.svc.order_repo.get_by_id(order.id).reminder_sent)

    def test_anti_ghosting_never_sends_second_reminder(self):
        order = self.svc.order_repo.create(
            OrderModel(store_order_id="AG-ONCE", customer_phone="201012345678", cart_items=[], total_amount=600.0)
        )
        future_7h = datetime.now(timezone.utc) + timedelta(hours=7)
        self.svc.anti_ghosting_worker.run_sweep(reference_time=future_7h)
        second_sweep = self.svc.anti_ghosting_worker.run_sweep(reference_time=future_7h + timedelta(hours=2))
        self.assertEqual(len(second_sweep), 0)

    def test_anti_ghosting_skips_orders_younger_than_6_hours(self):
        self.svc.order_repo.create(
            OrderModel(store_order_id="AG-RECENT", customer_phone="201012345678", cart_items=[], total_amount=600.0)
        )
        future_2h = datetime.now(timezone.utc) + timedelta(hours=2)
        reminded = self.svc.anti_ghosting_worker.run_sweep(reference_time=future_2h)
        self.assertEqual(len(reminded), 0)

    def test_anti_ghosting_skips_orders_where_customer_already_replied(self):
        order = self.svc.order_repo.create(
            OrderModel(store_order_id="AG-REPLIED", customer_phone="201012345678", cart_items=[], total_amount=600.0)
        )
        self.svc.agent_executor.process_customer_turn(order.id, "كام يوم الشحن؟")
        future_8h = datetime.now(timezone.utc) + timedelta(hours=8)
        reminded = self.svc.anti_ghosting_worker.run_sweep(reference_time=future_8h)
        self.assertEqual(len(reminded), 0)

    def test_fallback_worker_escalates_to_manual_call_after_24_hours(self):
        order = self.svc.order_repo.create(
            OrderModel(store_order_id="FB-24H", customer_phone="201012345678", cart_items=[], total_amount=750.0)
        )
        future_25h = datetime.now(timezone.utc) + timedelta(hours=25)
        escalated = self.svc.fallback_worker.run_sweep(reference_time=future_25h)
        self.assertEqual(len(escalated), 1)
        self.assertEqual(self.svc.order_repo.get_by_id(order.id).status, OrderStatus.MANUAL_CALL)

    def test_fallback_worker_skips_confirmed_orders(self):
        order = self.svc.order_repo.create(
            OrderModel(store_order_id="FB-CONF", customer_phone="201012345678", cart_items=[], total_amount=750.0)
        )
        self.svc.order_repo.update_status(order.id, OrderStatus.CONFIRMED)
        future_25h = datetime.now(timezone.utc) + timedelta(hours=25)
        escalated = self.svc.fallback_worker.run_sweep(reference_time=future_25h)
        self.assertEqual(len(escalated), 0)

    def test_fallback_worker_skips_orders_under_24_hours(self):
        self.svc.order_repo.create(
            OrderModel(store_order_id="FB-12H", customer_phone="201012345678", cart_items=[], total_amount=750.0)
        )
        future_12h = datetime.now(timezone.utc) + timedelta(hours=12)
        escalated = self.svc.fallback_worker.run_sweep(reference_time=future_12h)
        self.assertEqual(len(escalated), 0)

    def test_fallback_worker_logs_system_note_in_chat_history(self):
        order = self.svc.order_repo.create(
            OrderModel(store_order_id="FB-NOTE", customer_phone="201012345678", cart_items=[], total_amount=750.0)
        )
        future_26h = datetime.now(timezone.utc) + timedelta(hours=26)
        self.svc.fallback_worker.run_sweep(reference_time=future_26h)
        msgs = self.svc.chat_repo.get_history_for_order(order.id)
        self.assertTrue(any("MANUAL_CALL" in m.message_text for m in msgs))


class TestStoreWebhooksEndpoints(unittest.TestCase):
    """8 tests for app/api/v1/endpoints/store_webhooks.py"""

    def setUp(self):
        self.client, self.svc, self.db = build_isolated_test_client()

    def tearDown(self):
        self.db.close()

    def test_post_shopify_order_webhook_end_to_end(self):
        payload = {
            "id": 7001,
            "total_price": "950.00",
            "shipping_address": {"first_name": "رامي", "phone": "01012345678", "city": "القاهرة"},
            "line_items": [{"title": "سماعة", "quantity": 1, "price": "900.00"}],
        }
        resp = self.client.post("/api/webhooks/store?platform=shopify", json=payload)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["platform"], "shopify")
        self.assertEqual(data["orders"][0]["status"], "AWAITING_REPLY")

    def test_post_woocommerce_order_webhook(self):
        payload = {
            "id": 8001,
            "total": "620.00",
            "billing": {"first_name": "ندى", "phone": "01122334455", "city": "طنطا"},
            "line_items": [{"name": "كيبورد", "quantity": 1, "price": 570.0}],
        }
        resp = self.client.post("/api/webhooks/store?platform=woocommerce", json=payload)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["orders"][0]["store_order_id"], "WC-8001")

    def test_post_custom_json_order_webhook(self):
        payload = {
            "store_order_id": "CUST-303",
            "customer_name": "محمد سامح",
            "customer_phone": "01099887766",
            "shipping_address": "شبين الكوم، المنوفية",
            "product_name": "ماوس لوجيتك",
            "unit_price": 750.0,
        }
        resp = self.client.post("/api/webhooks/store", json=payload)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["orders"][0]["total_amount"], 750.0)

    def test_post_csv_bulk_upload_endpoint(self):
        csv_body = (
            "store_order_id,customer_name,customer_phone,shipping_address,product_name,quantity,unit_price\n"
            "CSV-10,عميل 1,01011112222,القاهرة,منتج أ,1,400\n"
            "CSV-11,عميل 2,01033334444,الجيزة,منتج ب,2,250\n"
        )
        resp = self.client.post("/api/webhooks/store/csv", json={"csv_content": csv_body})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["ingested_count"], 2)

    def test_strict_hmac_verification_rejects_bad_shopify_signature(self):
        client_strict, _, db_s = build_isolated_test_client(DEV_MODE_SKIP_SIGNATURE=False, SHOPIFY_WEBHOOK_SECRET="sec_123")
        try:
            payload = {"id": 1, "shipping_address": {"phone": "01012345678"}, "line_items": [{"title": "X", "price": "10"}]}
            resp = client_strict.post(
                "/api/webhooks/store?platform=shopify",
                json=payload,
                headers={"X-Shopify-Hmac-Sha256": "invalid_signature"},
            )
            self.assertEqual(resp.status_code, 401)
        finally:
            db_s.close()

    def test_strict_hmac_verification_accepts_valid_shopify_signature(self):
        client_strict, _, db_s = build_isolated_test_client(DEV_MODE_SKIP_SIGNATURE=False, SHOPIFY_WEBHOOK_SECRET="sec_123")
        try:
            raw_bytes = json.dumps(
                {"id": 2, "shipping_address": {"phone": "01012345678"}, "line_items": [{"title": "X", "price": "10"}]}
            ).encode("utf-8")
            valid_sig = compute_hmac_sha256_base64("sec_123", raw_bytes)
            resp = client_strict.post(
                "/api/webhooks/store?platform=shopify",
                content=raw_bytes,
                headers={"Content-Type": "application/json", "X-Shopify-Hmac-Sha256": valid_sig},
            )
            self.assertEqual(resp.status_code, 200)
        finally:
            db_s.close()

    def test_invalid_json_returns_422(self):
        resp = self.client.post("/api/webhooks/store", content=b"{invalid_json")
        self.assertEqual(resp.status_code, 422)

    def test_missing_phone_in_webhook_returns_422(self):
        resp = self.client.post("/api/webhooks/store", json={"store_order_id": "BAD-1", "product_name": "X"})
        self.assertEqual(resp.status_code, 422)


class TestWhatsAppIncomingWebhookEndpoints(unittest.TestCase):
    """8 tests for app/api/v1/endpoints/whatsapp_webhooks.py"""

    def setUp(self):
        self.client, self.svc, self.db = build_isolated_test_client()
        self.client.post(
            "/api/webhooks/store",
            json={
                "store_order_id": "WA-ORD-1",
                "customer_name": "محمد سامح",
                "customer_phone": "01012345678",
                "shipping_address": "شبين الكوم، المنوفية",
                "product_name": "سماعة",
                "unit_price": 800.0,
            },
        )

    def tearDown(self):
        self.db.close()

    def test_incoming_text_affirmation_confirms_order(self):
        resp = self.client.post(
            "/api/whatsapp/incoming",
            json={
                "event": "message.received",
                "data": {"chatId": "201012345678@c.us", "type": "chat", "body": "أيوه تمام العنوان صح أكد الأوردر"},
            },
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["agent_result"]["order_status"], "CONFIRMED")

    def test_incoming_voice_note_ptt_transcribed_and_confirmed(self):
        b64_audio = base64.b64encode(b"OggS_fake_egyptian_audio_voice_note_stream_12345").decode()
        resp = self.client.post(
            "/api/whatsapp/incoming",
            json={
                "event": "message.received",
                "data": {
                    "chatId": "201012345678@c.us",
                    "type": "ptt",
                    "mimeType": "audio/ogg",
                    "mediaBase64": b64_audio,
                    "simulatedTranscript": "تمام يا باشا العنوان مظبوط وابعت الأوردر",
                },
            },
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["media_type"], "audio")
        self.assertEqual(data["agent_result"]["order_status"], "CONFIRMED")

    def test_incoming_upsell_acceptance_adds_item_and_updates_total(self):
        resp = self.client.post(
            "/api/whatsapp/incoming",
            json={
                "event": "message.received",
                "data": {"chatId": "201012345678@c.us", "type": "chat", "body": "موافق ضيف العرض للأوردر"},
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["agent_result"]["total_amount"], 999.0)

    def test_incoming_cancellation_cancels_order(self):
        resp = self.client.post(
            "/api/whatsapp/incoming",
            json={
                "event": "message.received",
                "data": {"chatId": "201012345678@c.us", "type": "chat", "body": "معلش الغي الطلب"},
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["agent_result"]["order_status"], "CANCELLED")

    def test_incoming_group_message_is_ignored(self):
        resp = self.client.post(
            "/api/whatsapp/incoming",
            json={"event": "message.received", "data": {"chatId": "120363@g.us", "isGroup": True, "body": "Hello"}},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["status"], "ignored")

    def test_incoming_from_me_message_is_ignored(self):
        resp = self.client.post(
            "/api/whatsapp/incoming",
            json={"event": "message.received", "data": {"chatId": "201012345678@c.us", "fromMe": True, "body": "Bot"}},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["status"], "ignored")

    def test_incoming_unknown_phone_returns_404(self):
        resp = self.client.post(
            "/api/whatsapp/incoming",
            json={"event": "message.received", "data": {"chatId": "201055555555@c.us", "body": "مرحبا"}},
        )
        self.assertEqual(resp.status_code, 404)

    def test_strict_openwa_hmac_signature_verification(self):
        client_strict, svc_s, db_s = build_isolated_test_client(
            DEV_MODE_SKIP_SIGNATURE=False, OPENWA_WEBHOOK_SECRET="openwa_sec_99"
        )
        try:
            svc_s.order_repo.create(
                OrderModel(store_order_id="S-1", customer_phone="201012345678", cart_items=[], total_amount=500.0)
            )
            raw = json.dumps(
                {"event": "message.received", "data": {"chatId": "201012345678@c.us", "body": "أيوه تمام"}}
            ).encode("utf-8")
            sig = compute_hmac_sha256_hex("openwa_sec_99", raw)
            resp = client_strict.post(
                "/api/whatsapp/incoming",
                content=raw,
                headers={"Content-Type": "application/json", "X-OpenWA-Signature": f"sha256={sig}"},
            )
            self.assertEqual(resp.status_code, 200)
        finally:
            db_s.close()


class TestAdminAndHealthEndpoints(unittest.TestCase):
    """7 tests for app/api/v1/endpoints/orders_admin.py and health.py"""

    def setUp(self):
        self.client, self.svc, self.db = build_isolated_test_client()

    def tearDown(self):
        self.db.close()

    def test_health_endpoint_returns_healthy(self):
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["status"], "healthy")

    def test_dashboard_summary_endpoint_returns_metrics_and_knowledge(self):
        resp = self.client.get("/api/v1/dashboard/summary")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("metrics", data)
        self.assertGreaterEqual(len(data["knowledge_base"]), 4)

    def test_create_and_fetch_order_details_endpoint(self):
        create_resp = self.client.post(
            "/api/webhooks/store",
            json={"store_order_id": "ADM-1", "customer_phone": "01012345678", "product_name": "شاحن", "unit_price": 300},
        )
        order_id = create_resp.json()["orders"][0]["id"]
        detail_resp = self.client.get(f"/api/v1/orders/{order_id}")
        self.assertEqual(detail_resp.status_code, 200)
        self.assertEqual(detail_resp.json()["order"]["store_order_id"], "ADM-1")

    def test_human_operator_status_override_endpoint(self):
        create_resp = self.client.post(
            "/api/webhooks/store",
            json={"store_order_id": "ADM-2", "customer_phone": "01012345678", "product_name": "شاحن", "unit_price": 300},
        )
        order_id = create_resp.json()["orders"][0]["id"]
        patch_resp = self.client.patch(f"/api/v1/orders/{order_id}/status", json={"status": "MANUAL_CALL"})
        self.assertEqual(patch_resp.status_code, 200)
        self.assertEqual(patch_resp.json()["order"]["status"], "MANUAL_CALL")

    def test_knowledge_upsert_and_list_endpoints(self):
        post_resp = self.client.post(
            "/api/v1/knowledge",
            json={"topic": "سياسة التقسيط", "content": "متاح تقسيط عبر فاليو", "keywords": ["تقسيط", "فاليو"]},
        )
        self.assertEqual(post_resp.status_code, 200)
        list_resp = self.client.get("/api/v1/knowledge")
        topics = [k["topic"] for k in list_resp.json()["items"]]
        self.assertIn("سياسة التقسيط", topics)

    def test_trigger_anti_ghosting_endpoint(self):
        resp = self.client.post("/api/v1/workers/run-anti-ghosting")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["status"], "completed")

    def test_trigger_fallback_escalation_endpoint(self):
        resp = self.client.post("/api/v1/workers/run-fallback-escalation")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["status"], "completed")


class TestBeautifulUIDashboardAndFullE2EPipeline(unittest.TestCase):
    """7 tests for app/main.py, Beautiful UI Dashboard rendering, and multi-turn E2E user journeys"""

    def setUp(self):
        self.client, self.svc, self.db = build_isolated_test_client()

    def tearDown(self):
        self.db.close()

    def test_root_serves_beautiful_ui_arabic_dashboard_html(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("COD Confirmator V3.0", resp.text)
        self.assertIn("سجل تفكير الوكيل واستدعاء الأدوات", resp.text)

    def test_swagger_openapi_schema_accessible(self):
        resp = self.client.get("/openapi.json")
        self.assertEqual(resp.status_code, 200)
        paths = resp.json().get("paths", {})
        self.assertIn("/api/webhooks/store", paths)
        self.assertIn("/api/whatsapp/incoming", paths)

    def test_e2e_multi_turn_journey_question_then_confirm_then_upsell(self):
        # 1. Store sends Shopify webhook
        sh_resp = self.client.post(
            "/api/webhooks/store?platform=shopify",
            json={
                "id": 99001,
                "total_price": "1000.00",
                "shipping_address": {"first_name": "محمد", "last_name": "سامح", "phone": "01012345678", "city": "شبين الكوم"},
                "line_items": [{"title": "ساعة ذكية", "quantity": 1, "price": "950.00"}],
            },
        )
        order_id = sh_resp.json()["orders"][0]["id"]

        # 2. Customer asks shipping question first
        q_resp = self.client.post(
            "/api/whatsapp/incoming",
            json={"event": "message.received", "data": {"chatId": "201012345678@c.us", "body": "بكام الشحن للمنوفية؟"}},
        )
        self.assertEqual(q_resp.json()["agent_result"]["order_status"], "AWAITING_REPLY")
        self.assertIn("65 جنيه", q_resp.json()["agent_result"]["reply_text"])

        # 3. Customer sends Voice Note confirming the order
        b64 = base64.b64encode(b"OggS_voice_note_confirm_stream_bytes_123456").decode()
        c_resp = self.client.post(
            "/api/whatsapp/incoming",
            json={
                "event": "message.received",
                "data": {
                    "chatId": "201012345678@c.us",
                    "type": "ptt",
                    "mediaBase64": b64,
                    "simulatedTranscript": "أيوه تمام أكد الأوردر",
                },
            },
        )
        self.assertEqual(c_resp.json()["agent_result"]["order_status"], "CONFIRMED")

        # 4. Customer accepts the Upsell offer
        u_resp = self.client.post(
            "/api/whatsapp/incoming",
            json={"event": "message.received", "data": {"chatId": "201012345678@c.us", "body": "تمام ضيف العرض بتاع الباور بانك"}},
        )
        self.assertEqual(u_resp.json()["agent_result"]["total_amount"], 1199.0)

        # 5. Verify full 7-message transcript in Chat_History (1 welcome + 3 user + 3 bot)
        detail = self.client.get(f"/api/v1/orders/{order_id}").json()
        self.assertEqual(len(detail["chat_history"]), 7)

    def test_e2e_silent_customer_6h_reminder_then_24h_manual_call(self):
        # 1. Create order
        resp = self.client.post(
            "/api/webhooks/store",
            json={"store_order_id": "GHOST-1", "customer_phone": "01088776655", "product_name": "سماعة", "unit_price": 500},
        )
        order_id = resp.json()["orders"][0]["id"]

        # 2. After 7 hours -> Anti-Ghosting sends 1 reminder
        t_7h = datetime.now(timezone.utc) + timedelta(hours=7)
        rem = self.svc.anti_ghosting_worker.run_sweep(reference_time=t_7h)
        self.assertEqual(len(rem), 1)

        # 3. After 25 hours -> Fallback escalates to MANUAL_CALL
        t_25h = datetime.now(timezone.utc) + timedelta(hours=25)
        esc = self.svc.fallback_worker.run_sweep(reference_time=t_25h)
        self.assertEqual(len(esc), 1)
        self.assertEqual(self.svc.order_repo.get_by_id(order_id).status, OrderStatus.MANUAL_CALL)

    def test_e2e_batch_csv_with_rate_limit_protection(self):
        client_lim, _, db_lim = build_isolated_test_client(HOURLY_WARMUP_MESSAGE_LIMIT=2)
        try:
            csv_data = (
                "store_order_id,customer_phone,product_name,unit_price\n"
                "B-1,01011111111,P1,100\n"
                "B-2,01022222222,P2,200\n"
                "B-3,01033333333,P3,300\n"
            )
            resp = client_lim.post("/api/webhooks/store/csv", json={"csv_content": csv_data})
            tasks = resp.json()["queued_tasks"]
            statuses = [t["status"] for t in tasks]
            self.assertEqual(statuses.count("SENT"), 2)
            self.assertEqual(statuses.count("DEFERRED_RATE_LIMIT"), 1)
        finally:
            db_lim.close()

    def test_e2e_baileys_engine_profile_reflection_in_dashboard(self):
        client_b, _, db_b = build_isolated_test_client(OPENWA_ENGINE_TYPE="baileys")
        try:
            summary = client_b.get("/api/v1/dashboard/summary").json()
            self.assertEqual(summary["openwa_profile"]["engine"], "baileys")
            self.assertIn("30-80 MB", summary["openwa_profile"]["estimated_ram_mb"])
        finally:
            db_b.close()

    def test_e2e_trace_buffer_captures_full_pipeline_events(self):
        self.client.post(
            "/api/webhooks/store",
            json={"store_order_id": "TR-1", "customer_phone": "01012345678", "product_name": "ماوس", "unit_price": 300},
        )
        self.client.post(
            "/api/whatsapp/incoming",
            json={"event": "message.received", "data": {"chatId": "201012345678@c.us", "body": "أيوه تمام أكد الأوردر"}},
        )
        summary = self.client.get("/api/v1/dashboard/summary").json()
        stages = {t["stage"] for t in summary["agent_traces"]}
        self.assertIn("throttle_sent", stages)
        self.assertIn("tool_call", stages)


    def test_duplicate_external_message_id_idempotency(self):
        self.client.post(
            "/api/webhooks/store",
            json={"store_order_id": "IDEMP-1", "customer_phone": "01012345678", "product_name": "ماوس", "unit_price": 300},
        )
        payload = {
            "event": "message.received",
            "data": {"id": "dup-msg-777", "chatId": "201012345678@c.us", "body": "كام يوم الشحن؟"},
        }
        first = self.client.post("/api/whatsapp/incoming", json=payload)
        second = self.client.post("/api/whatsapp/incoming", json=payload)
        self.assertEqual(first.json()["status"], "processed")
        self.assertEqual(second.json()["status"], "ignored")




class TestRareAndWeirdEdgeCaseScenarios(unittest.TestCase):
    """16 comprehensive tests for rare, weird, and adversarial multi-turn chat & time-simulation edge cases."""

    def setUp(self):
        self.client, self.svc, self.db = build_isolated_test_client()
        resp = self.client.post(
            "/api/webhooks/store",
            json={
                "store_order_id": "EDGE-850",
                "customer_name": "محمد سامح",
                "customer_phone": "01012345678",
                "shipping_address": "شبين الكوم، المنوفية",
                "product_name": "سماعة محيطية جيمنج RGB",
                "unit_price": 850.0,
            },
        )
        self.order_id = resp.json()["orders"][0]["id"]

    def tearDown(self):
        self.db.close()

    def _send_chat(self, body: str):
        return self.client.post(
            "/api/whatsapp/incoming",
            json={
                "event": "message.received",
                "data": {"id": f"msg-{ body }-{ id(body) }", "chatId": "201012345678@c.us", "body": body},
            },
        ).json()

    def test_1_clicking_accept_upsell_4_times_never_inflates_price_beyond_1049(self):
        """Fixes the 850 -> 1646 bug: clicking accept upsell 4 times adds 199 EGP exactly ONCE (850 + 199 = 1049)."""
        for i in range(4):
            res = self.client.post(
                "/api/whatsapp/incoming",
                json={
                    "event": "message.received",
                    "data": {"id": f"up-click-{i}", "chatId": "201012345678@c.us", "body": "موافق ضيف العرض بتاع الباور بانك للأوردر"},
                },
            ).json()
        order = self.svc.order_repo.get_by_id(self.order_id)
        self.assertEqual(order.total_amount, 1049.0)
        self.assertEqual(len(order.cart_items), 2)
        self.assertEqual(res["agent_result"]["tool_executed"]["status"], "already_added")

    def test_2_confirm_then_cancel_then_try_upsell_is_blocked(self):
        """If customer confirms, then cancels, and then clicks 'accept upsell', upsell is blocked because order is CANCELLED."""
        self.client.post("/api/whatsapp/incoming", json={"event": "message.received", "data": {"id": "m1", "chatId": "201012345678@c.us", "body": "أيوه تمام أكد الأوردر"}})
        self.client.post("/api/whatsapp/incoming", json={"event": "message.received", "data": {"id": "m2", "chatId": "201012345678@c.us", "body": "معلش الغي الطلب مش عايزه"}})
        res = self.client.post("/api/whatsapp/incoming", json={"event": "message.received", "data": {"id": "m3", "chatId": "201012345678@c.us", "body": "موافق ضيف العرض"}}).json()
        order = self.svc.order_repo.get_by_id(self.order_id)
        self.assertEqual(order.status, OrderStatus.CANCELLED)
        self.assertEqual(order.total_amount, 850.0)
        self.assertIn("تم إلغاؤه بالفعل", res["agent_result"]["reply_text"])

    def test_3_cancelled_order_blocks_accidental_confirm_without_explicit_reactivation(self):
        """If order is CANCELLED, clicking 'confirm_order' button says order is cancelled and asks for explicit 'فعل الطلب'."""
        self.client.post("/api/whatsapp/incoming", json={"event": "message.received", "data": {"id": "c1", "chatId": "201012345678@c.us", "body": "الغي الطلب"}})
        res = self.client.post("/api/whatsapp/incoming", json={"event": "message.received", "data": {"id": "c2", "chatId": "201012345678@c.us", "body": "أيوه تمام العنوان صحيح أكد الأوردر"}}).json()
        order = self.svc.order_repo.get_by_id(self.order_id)
        self.assertEqual(order.status, OrderStatus.CANCELLED)
        self.assertIn("فعل الطلب", res["agent_result"]["reply_text"])

    def test_4_cancelled_order_can_be_explicitly_reactivated_by_customer(self):
        """When customer explicitly writes 'فعل الطلب', a CANCELLED order transitions back to CONFIRMED."""
        self.client.post("/api/whatsapp/incoming", json={"event": "message.received", "data": {"id": "r1", "chatId": "201012345678@c.us", "body": "الغي الطلب"}})
        res = self.client.post("/api/whatsapp/incoming", json={"event": "message.received", "data": {"id": "r2", "chatId": "201012345678@c.us", "body": "فعل الطلب من جديد وأكده لو سمحت"}}).json()
        order = self.svc.order_repo.get_by_id(self.order_id)
        self.assertEqual(order.status, OrderStatus.CONFIRMED)
        self.assertIn("إعادة تفعيل", res["agent_result"]["reply_text"])

    def test_5_cancelled_orders_excluded_from_active_pipeline_value(self):
        """Fixes the 2996 pipeline inflation: cancelled orders are excluded from total_pipeline_value and confirmed_revenue."""
        # Create second order worth 1350
        self.client.post(
            "/api/webhooks/store",
            json={"store_order_id": "EDGE-1350", "customer_phone": "01122334455", "product_name": "سماعة برو", "unit_price": 1350.0},
        )
        # Cancel first order (850)
        self.client.post("/api/whatsapp/incoming", json={"event": "message.received", "data": {"id": "p1", "chatId": "201012345678@c.us", "body": "الغي الطلب"}})
        metrics = self.client.get("/api/v1/dashboard/summary").json()["metrics"]
        self.assertEqual(metrics["total_pipeline_value"], 1350.0)
        self.assertEqual(metrics["cancelled_value"], 850.0)
        self.assertEqual(metrics["confirmed_revenue"], 0.0)

    def test_6_upsell_then_cancel_removes_order_from_confirmed_revenue_and_upsell_count(self):
        """If an order gets upsell (850+199=1049) and then customer cancels it, confirmed_revenue and upsell_orders_count drop to 0."""
        self.client.post("/api/whatsapp/incoming", json={"event": "message.received", "data": {"id": "u1", "chatId": "201012345678@c.us", "body": "موافق ضيف العرض"}})
        m_before = self.client.get("/api/v1/dashboard/summary").json()["metrics"]
        self.assertEqual(m_before["confirmed_revenue"], 1049.0)
        self.assertEqual(m_before["upsell_orders_count"], 1)

        self.client.post("/api/whatsapp/incoming", json={"event": "message.received", "data": {"id": "u2", "chatId": "201012345678@c.us", "body": "معلش الغي الطلب خالص"}})
        m_after = self.client.get("/api/v1/dashboard/summary").json()["metrics"]
        self.assertEqual(m_after["confirmed_revenue"], 0.0)
        self.assertEqual(m_after["upsell_orders_count"], 0)
        self.assertEqual(m_after["total_pipeline_value"], 0.0)

    def test_7_clicking_confirm_order_multiple_times_is_idempotent(self):
        """Clicking confirm_order 3 times in a row keeps status CONFIRMED and does not corrupt total_amount."""
        for i in range(3):
            res = self.client.post("/api/whatsapp/incoming", json={"event": "message.received", "data": {"id": f"cf-{i}", "chatId": "201012345678@c.us", "body": "أيوه تمام العنوان صحيح أكد الأوردر"}}).json()
        order = self.svc.order_repo.get_by_id(self.order_id)
        self.assertEqual(order.status, OrderStatus.CONFIRMED)
        self.assertEqual(order.total_amount, 850.0)
        self.assertEqual(res["agent_result"]["tool_executed"]["status"], "already_confirmed")

    def test_8_declining_upsell_politely_keeps_order_confirmed_at_base_price(self):
        """When customer says 'لا خلي الأوردر الأساسي بس من غير العرض', order stays CONFIRMED at 850 EGP."""
        res = self.client.post("/api/whatsapp/incoming", json={"event": "message.received", "data": {"id": "dec-1", "chatId": "201012345678@c.us", "body": "لا خلي الأوردر الأساسي بس من غير العرض"}}).json()
        order = self.svc.order_repo.get_by_id(self.order_id)
        self.assertEqual(order.status, OrderStatus.CONFIRMED)
        self.assertEqual(order.total_amount, 850.0)

    def test_9_updating_address_after_confirmation_updates_address_cleanly(self):
        """Customer confirms order, then sends a new detailed address -> address updates while staying CONFIRMED."""
        self.client.post("/api/whatsapp/incoming", json={"event": "message.received", "data": {"id": "ad-1", "chatId": "201012345678@c.us", "body": "أيوه تمام أكد"}})
        self.client.post("/api/whatsapp/incoming", json={"event": "message.received", "data": {"id": "ad-2", "chatId": "201012345678@c.us", "body": "معلش العنوان الجديد شارع سعد زغلول برج الأمل شبين الكوم المنوفية"}})
        order = self.svc.order_repo.get_by_id(self.order_id)
        self.assertEqual(order.status, OrderStatus.CONFIRMED)
        self.assertIn("سعد زغلول", order.shipping_address)

    def test_10_simulate_6_hours_endpoint_triggers_anti_ghosting_immediately_on_new_order(self):
        """Fixes the 6-hour button testability: calling `?simulate_hours=7` reminds a newly created silent order immediately."""
        res = self.client.post("/api/v1/workers/run-anti-ghosting?simulate_hours=7").json()
        self.assertEqual(res["reminded_count"], 1)
        self.assertIn("تم إرسال رسالة تذكير الـ 6 ساعات", res["message_ar"])
        order = self.svc.order_repo.get_by_id(self.order_id)
        self.assertTrue(order.reminder_sent)

    def test_11_simulate_24_hours_endpoint_triggers_manual_call_immediately_on_new_order(self):
        """Fixes the 24-hour button testability: calling `?simulate_hours=25` escalates a newly created silent order to MANUAL_CALL."""
        res = self.client.post("/api/v1/workers/run-fallback-escalation?simulate_hours=25").json()
        self.assertEqual(res["escalated_count"], 1)
        self.assertIn("MANUAL_CALL", res["message_ar"])
        order = self.svc.order_repo.get_by_id(self.order_id)
        self.assertEqual(order.status, OrderStatus.MANUAL_CALL)

    def test_12_real_time_sweep_returns_clear_arabic_explanation_when_0_orders_match(self):
        """Calling real-time sweep (`simulate_hours=0`) on a brand new order returns a clear Arabic message explaining why 0 matched."""
        res6 = self.client.post("/api/v1/workers/run-anti-ghosting?simulate_hours=0").json()
        res24 = self.client.post("/api/v1/workers/run-fallback-escalation?simulate_hours=0").json()
        self.assertEqual(res6["reminded_count"], 0)
        self.assertIn("لا توجد طلبات مر عليها 6 ساعات", res6["message_ar"])
        self.assertEqual(res24["escalated_count"], 0)
        self.assertIn("لا توجد طلبات مر عليها 24 ساعة", res24["message_ar"])

    def test_13_customer_replies_after_manual_call_escalation_can_still_confirm_order(self):
        """If an order was escalated to MANUAL_CALL after 24h, and then the customer finally replies on WhatsApp confirming it, it transitions to CONFIRMED!"""
        self.client.post("/api/v1/workers/run-fallback-escalation?simulate_hours=25")
        self.assertEqual(self.svc.order_repo.get_by_id(self.order_id).status, OrderStatus.MANUAL_CALL)

        self.client.post("/api/whatsapp/incoming", json={"event": "message.received", "data": {"id": "late-1", "chatId": "201012345678@c.us", "body": "معلش كنت نايم، أيوه العنوان مظبوط أكد الأوردر"}})
        self.assertEqual(self.svc.order_repo.get_by_id(self.order_id).status, OrderStatus.CONFIRMED)

    def test_14_asking_shipping_question_after_confirmation_keeps_order_confirmed(self):
        """If customer asks a RAG question after already confirming the order, agent answers from RAG and keeps order CONFIRMED."""
        self.client.post("/api/whatsapp/incoming", json={"event": "message.received", "data": {"id": "q-1", "chatId": "201012345678@c.us", "body": "أيوه تمام أكد الأوردر"}})
        res = self.client.post("/api/whatsapp/incoming", json={"event": "message.received", "data": {"id": "q-2", "chatId": "201012345678@c.us", "body": "طيب هو الشحن للمنوفية هيوصل في كام يوم؟"}}).json()
        self.assertEqual(res["agent_result"]["order_status"], "CONFIRMED")
        self.assertIn("أوردرك مؤكد بالفعل", res["agent_result"]["reply_text"])

    def test_15_llm_hallucinating_duplicate_upsell_is_blocked_by_toolkit_guard(self):
        """Even if an external LLM (Gemini/Groq) tries to call `upsell_product` a second time, `AgentToolkit` blocks price inflation."""
        tk = self.svc.agent_executor.toolkit
        first = tk.upsell_product(self.order_id)
        second = tk.upsell_product(self.order_id)
        self.assertEqual(first["status"], "success")
        self.assertEqual(second["status"], "already_added")
        self.assertEqual(self.svc.order_repo.get_by_id(self.order_id).total_amount, 1049.0)

    def test_16_llm_hallucinating_confirm_on_cancelled_order_is_blocked_by_toolkit_guard(self):
        """Even if an external LLM tries to call `confirm_order` on a CANCELLED order without allow_reactivate, `AgentToolkit` blocks it."""
        tk = self.svc.agent_executor.toolkit
        tk.cancel_order(self.order_id, reason="Test cancel")
        res = tk.confirm_order(self.order_id, allow_reactivate=False)
        self.assertEqual(res["status"], "blocked_cancelled")
        self.assertEqual(self.svc.order_repo.get_by_id(self.order_id).status, OrderStatus.CANCELLED)



    def test_17_multiple_orders_same_phone_prefers_active_over_cancelled(self):
        """If customer has an old CANCELLED order and a newer CANCELLED order vs an active order on the same phone, active order is targeted."""
        # Cancel first order (EDGE-850)
        self.client.post("/api/whatsapp/incoming", json={"event": "message.received", "data": {"id": "m-c1", "chatId": "201012345678@c.us", "body": "الغي الطلب"}})
        # Create new active order for same phone
        r2 = self.client.post("/api/webhooks/store", json={"store_order_id": "EDGE-NEW-900", "customer_phone": "01012345678", "product_name": "كيبورد", "unit_price": 900.0})
        new_id = r2.json()["orders"][0]["id"]
        # Confirm via WhatsApp -> should confirm EDGE-NEW-900
        self.client.post("/api/whatsapp/incoming", json={"event": "message.received", "data": {"id": "m-c2", "chatId": "201012345678@c.us", "body": "أيوه تمام أكد الأوردر"}})
        self.assertEqual(self.svc.order_repo.get_by_id(new_id).status, OrderStatus.CONFIRMED)
        self.assertEqual(self.svc.order_repo.get_by_id(self.order_id).status, OrderStatus.CANCELLED)

    def test_18_reset_demo_orders_endpoint_clears_orders_and_traces(self):
        """POST /api/v1/orders/reset-demo wipes demo orders and resets metrics to 0 without deleting database tables."""
        res = self.client.post("/api/v1/orders/reset-demo")
        self.assertEqual(res.status_code, 200)
        summary = self.client.get("/api/v1/dashboard/summary").json()
        self.assertEqual(summary["metrics"]["total_orders"], 0)
        self.assertEqual(summary["metrics"]["total_pipeline_value"], 0.0)


if __name__ == "__main__":
    unittest.main()