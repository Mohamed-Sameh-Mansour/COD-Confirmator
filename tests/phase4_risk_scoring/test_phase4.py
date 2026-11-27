"""
Phase 4 Test Suite: Risk Scoring & Smart Routing (customer history + address quality -> LOW / MEDIUM / HIGH).
HIGH -> MANUAL_CALL (employee phones the customer) | LOW / MEDIUM -> WhatsApp.
After contact (call or WhatsApp) the risk is recalculated and stored for the dashboard.
"""
import unittest
from datetime import datetime, timedelta, timezone
from app.api.deps import ServiceContainer
from app.core.config import Settings
from app.db.session import DatabaseManager
from app.models.chat_history import SenderType
from app.models.order import CartItem, OrderModel, OrderStatus
from app.services.risk.risk_engine import (
    RiskEngine,
    is_valid_egyptian_mobile,
    score_address_quality,
)

GOOD_ADDRESS = "شبين الكوم، شارع الجلاء البحري عمارة 5 الدور 3 شقة 8 بجوار مسجد الرحمن، المنوفية"
OK_ADDRESS = "شبين الكوم، شارع الجلاء البحري، المنوفية"


def build_svc(**overrides):
    cfg = Settings(
        OPENWA_MOCK_MODE=True,
        DEV_MODE_SKIP_SIGNATURE=True,
        GEMINI_API_KEY="",
        GROQ_API_KEY="",
        **overrides,
    )
    db = DatabaseManager("sqlite:///:memory:")
    db.init_schema()
    svc = ServiceContainer(cfg=cfg, db=db)
    svc.knowledge_repo.seed_default_egyptian_store_policies()
    return svc, db


def make_order(svc, store_id, phone="01012345678", name="محمد سامح منصور", address=OK_ADDRESS, status=OrderStatus.PENDING_CONTACT):
    order = OrderModel(
        store_order_id=store_id,
        customer_phone=phone,
        customer_name=name,
        shipping_address=address,
        cart_items=[CartItem(product_id="P1", name="سماعة", quantity=1, unit_price=850.0)],
        total_amount=850.0,
        status=status,
    )
    return svc.order_repo.create(order)


class TestRiskEngine(unittest.TestCase):
    def setUp(self):
        self.engine = RiskEngine(medium_threshold=25, high_threshold=50)

    def test_new_customer_with_clear_address_is_low(self):
        a = self.engine.assess_new_order("محمد سامح", "01012345678", GOOD_ADDRESS, {})
        self.assertEqual(a.level, "LOW")
        self.assertEqual(a.recommended_channel, "WHATSAPP")

    def test_new_customer_with_vague_address_is_medium(self):
        a = self.engine.assess_new_order("أحمد", "01012345678", "القاهرة", {})
        self.assertEqual(a.level, "MEDIUM")
        self.assertEqual(a.recommended_channel, "WHATSAPP")

    def test_missing_address_and_bad_phone_is_high(self):
        a = self.engine.assess_new_order("أحمد", "0123", "غير محدد", {})
        self.assertEqual(a.level, "HIGH")
        self.assertEqual(a.recommended_channel, "MANUAL_CALL")

    def test_previous_cancellations_raise_risk(self):
        base = self.engine.assess_new_order("محمد سامح", "01012345678", OK_ADDRESS, {"total_orders": 1, "confirmed": 1})
        cancelled = self.engine.assess_new_order("محمد سامح", "01012345678", OK_ADDRESS, {"total_orders": 2, "confirmed": 1, "cancelled": 1})
        self.assertGreater(cancelled.score, base.score)

    def test_two_cancellations_with_clear_address_is_high(self):
        a = self.engine.assess_new_order("محمد سامح", "01012345678", GOOD_ADDRESS, {"total_orders": 2, "cancelled": 2})
        self.assertEqual(a.level, "HIGH")

    def test_no_reply_history_raises_risk(self):
        clean = self.engine.assess_new_order("محمد سامح", "01012345678", OK_ADDRESS, {"total_orders": 1})
        ghost = self.engine.assess_new_order("محمد سامح", "01012345678", OK_ADDRESS, {"total_orders": 2, "no_reply": 1})
        self.assertGreater(ghost.score, clean.score)

    def test_confirmed_history_lowers_risk_and_score_never_below_zero(self):
        a = self.engine.assess_new_order("محمد سامح", "01012345678", GOOD_ADDRESS, {"total_orders": 9, "confirmed": 9})
        self.assertEqual(a.score, 0)

    def test_address_quality_ordering(self):
        self.assertEqual(score_address_quality("غير محدد"), 0)
        self.assertLess(score_address_quality("القاهرة"), score_address_quality(OK_ADDRESS))
        self.assertLess(score_address_quality(OK_ADDRESS), score_address_quality(GOOD_ADDRESS))

    def test_arabic_indic_digits_count_as_building_number(self):
        self.assertGreater(score_address_quality("القاهرة شارع التحرير ١٢"), score_address_quality("القاهرة شارع التحرير"))

    def test_egyptian_mobile_validation(self):
        self.assertTrue(is_valid_egyptian_mobile("01012345678"))
        self.assertTrue(is_valid_egyptian_mobile("+201012345678"))
        self.assertTrue(is_valid_egyptian_mobile("201212345678"))
        self.assertFalse(is_valid_egyptian_mobile("0123"))
        self.assertFalse(is_valid_egyptian_mobile("01312345678"))

    def test_apply_event_moves_score_and_clamps(self):
        self.assertEqual(self.engine.apply_event(40, "call_confirmed").score, 10)
        self.assertEqual(self.engine.apply_event(10, "call_confirmed").score, 0)
        self.assertEqual(self.engine.apply_event(90, "wrong_number").score, 100)
        with self.assertRaises(ValueError):
            self.engine.apply_event(40, "not_an_event")

    def test_thresholds_are_configurable(self):
        strict = RiskEngine(medium_threshold=10, high_threshold=20)
        a = strict.assess_new_order("محمد سامح", "01012345678", OK_ADDRESS, {})
        self.assertEqual(a.level, "HIGH")


class TestSchemaMigration(unittest.TestCase):
    def test_old_orders_table_gets_risk_columns(self):
        db = DatabaseManager("sqlite:///:memory:")
        with db.get_connection() as conn:
            conn.execute(
                """CREATE TABLE Orders (id INTEGER PRIMARY KEY AUTOINCREMENT, store_order_id TEXT NOT NULL UNIQUE,
                customer_name TEXT NOT NULL DEFAULT 'x', customer_phone TEXT NOT NULL, shipping_address TEXT NOT NULL DEFAULT 'x',
                cart_items TEXT NOT NULL DEFAULT '[]', total_amount REAL NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'PENDING_CONTACT',
                platform TEXT NOT NULL DEFAULT 'custom', reminder_sent INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"""
            )
            conn.execute(
                "INSERT INTO Orders (store_order_id, customer_phone, created_at, updated_at) VALUES ('OLD-1','01012345678','t','t')"
            )
        db.init_schema()
        db.init_schema()  # running twice must be safe
        svc = ServiceContainer(cfg=Settings(OPENWA_MOCK_MODE=True), db=db)
        old = svc.order_repo.get_by_store_order_id("OLD-1")
        self.assertEqual(old.risk_level, "")
        self.assertEqual(old.risk_score, 0)
        db.close()


class TestNewOrderRouting(unittest.TestCase):
    def setUp(self):
        self.svc, self.db = build_svc()

    def tearDown(self):
        self.db.close()

    def test_low_risk_order_goes_to_whatsapp(self):
        o = make_order(self.svc, "R-1", address=GOOD_ADDRESS)
        res = self.svc.risk_service.process_new_order(o.id)
        after = self.svc.order_repo.get_by_id(o.id)
        self.assertEqual(res["status"], "SENT")
        self.assertEqual(after.status, OrderStatus.AWAITING_REPLY)
        self.assertEqual(after.contact_channel, "WHATSAPP")
        self.assertEqual(after.risk_level, "LOW")
        self.assertEqual(after.initial_risk_score, after.risk_score)

    def test_medium_risk_order_also_goes_to_whatsapp(self):
        o = make_order(self.svc, "R-2", name="أحمد", address="القاهرة")
        res = self.svc.risk_service.process_new_order(o.id)
        after = self.svc.order_repo.get_by_id(o.id)
        self.assertEqual(after.risk_level, "MEDIUM")
        self.assertEqual(res["status"], "SENT")
        self.assertEqual(after.status, OrderStatus.AWAITING_REPLY)

    def test_high_risk_order_goes_to_manual_call_without_whatsapp(self):
        o = make_order(self.svc, "R-3", phone="0123", name="أحمد", address="غير محدد")
        res = self.svc.risk_service.process_new_order(o.id)
        after = self.svc.order_repo.get_by_id(o.id)
        self.assertEqual(res["status"], "ROUTED_MANUAL_CALL")
        self.assertEqual(after.status, OrderStatus.MANUAL_CALL)
        self.assertEqual(after.contact_channel, "MANUAL_CALL")
        self.assertEqual(after.risk_level, "HIGH")
        bot_msgs = [m for m in self.svc.chat_repo.get_history_for_order(o.id) if m.sender_type == SenderType.BOT]
        self.assertEqual(bot_msgs, [])  # no WhatsApp message was sent
        self.assertTrue(after.risk_reasons)

    def test_customer_history_changes_routing(self):
        for i in range(2):
            c = make_order(self.svc, f"OLD-{i}", status=OrderStatus.CANCELLED)
        new = make_order(self.svc, "NEW-1", address=GOOD_ADDRESS)
        self.svc.risk_service.process_new_order(new.id)
        after = self.svc.order_repo.get_by_id(new.id)
        self.assertEqual(after.risk_level, "HIGH")
        self.assertEqual(after.status, OrderStatus.MANUAL_CALL)
        self.assertTrue(any("ألغى 2" in r for r in after.risk_reasons))

    def test_processing_same_order_twice_does_not_resend(self):
        o = make_order(self.svc, "R-4", address=GOOD_ADDRESS)
        self.svc.risk_service.process_new_order(o.id)
        res2 = self.svc.risk_service.process_new_order(o.id)
        self.assertEqual(res2["status"], "SKIPPED_ALREADY_ROUTED")
        bot_msgs = [m for m in self.svc.chat_repo.get_history_for_order(o.id) if m.sender_type == SenderType.BOT]
        self.assertEqual(len(bot_msgs), 1)

    def test_metrics_include_risk_breakdown(self):
        self.svc.risk_service.process_new_order(make_order(self.svc, "M-1", address=GOOD_ADDRESS).id)
        self.svc.risk_service.process_new_order(make_order(self.svc, "M-2", phone="0123", name="أحمد", address="غير محدد").id)
        make_order(self.svc, "M-3", phone="01022222222")  # never assessed
        m = self.svc.order_repo.get_metrics_summary()
        self.assertEqual(m["risk_breakdown"]["LOW"], 1)
        self.assertEqual(m["risk_breakdown"]["HIGH"], 1)
        self.assertEqual(m["risk_breakdown"]["UNASSESSED"], 1)
        self.assertGreater(m["avg_risk_score"], 0)


class TestAfterCall(unittest.TestCase):
    def setUp(self):
        self.svc, self.db = build_svc()
        o = make_order(self.svc, "C-1", phone="0123", name="أحمد", address="غير محدد")
        self.svc.risk_service.process_new_order(o.id)
        self.order_id = o.id
        self.before = self.svc.order_repo.get_by_id(o.id)

    def tearDown(self):
        self.db.close()

    def test_call_confirmed_confirms_order_and_lowers_risk(self):
        after = self.svc.risk_service.record_call_outcome(self.order_id, "confirmed")
        self.assertEqual(after.status, OrderStatus.CONFIRMED)
        self.assertLess(after.risk_score, self.before.risk_score)
        self.assertEqual(after.initial_risk_score, self.before.initial_risk_score)  # initial score is kept for reference

    def test_call_cancelled_cancels_order_and_raises_risk(self):
        after = self.svc.risk_service.record_call_outcome(self.order_id, "cancelled", notes="العميل غير مهتم")
        self.assertEqual(after.status, OrderStatus.CANCELLED)
        self.assertGreater(after.risk_score, self.before.risk_score)
        self.assertTrue(any("العميل غير مهتم" in r for r in after.risk_reasons))

    def test_no_answer_keeps_order_in_call_queue_and_raises_risk(self):
        after = self.svc.risk_service.record_call_outcome(self.order_id, "no_answer")
        self.assertEqual(after.status, OrderStatus.MANUAL_CALL)
        self.assertGreater(after.risk_score, self.before.risk_score)

    def test_wrong_number_cancels_order(self):
        after = self.svc.risk_service.record_call_outcome(self.order_id, "wrong_number")
        self.assertEqual(after.status, OrderStatus.CANCELLED)
        self.assertEqual(after.risk_level, "HIGH")

    def test_corrected_address_during_call_updates_address_and_lowers_risk(self):
        after = self.svc.risk_service.record_call_outcome(self.order_id, "confirmed", updated_address=GOOD_ADDRESS)
        self.assertEqual(after.shipping_address, GOOD_ADDRESS)
        plain = self.svc.risk_service.engine.apply_event(self.before.risk_score, "call_confirmed")
        self.assertLess(after.risk_score, plain.score)

    def test_unknown_outcome_raises(self):
        with self.assertRaises(ValueError):
            self.svc.risk_service.record_call_outcome(self.order_id, "maybe")

    def test_call_outcome_is_logged_in_chat_history(self):
        self.svc.risk_service.record_call_outcome(self.order_id, "confirmed")
        msgs = self.svc.chat_repo.get_history_for_order(self.order_id)
        self.assertTrue(any(m.sender_type == SenderType.SYSTEM and "نتيجة المكالمة" in m.message_text for m in msgs))


class TestAfterWhatsApp(unittest.TestCase):
    def setUp(self):
        self.svc, self.db = build_svc()

    def tearDown(self):
        self.db.close()

    def _routed_whatsapp_order(self, store_id="W-1", **kw):
        o = make_order(self.svc, store_id, **kw)
        self.svc.risk_service.process_new_order(o.id)
        return self.svc.order_repo.get_by_id(o.id)

    def _customer_says(self, order, text):
        prev = self.svc.order_repo.get_by_id(order.id).status
        self.svc.agent_executor.process_customer_turn(order.id, text)
        return self.svc.risk_service.reassess_after_whatsapp(order.id, previous_status=prev)

    def test_whatsapp_confirmation_lowers_risk(self):
        order = self._routed_whatsapp_order(name="أحمد", address="القاهرة")
        res = self._customer_says(order, "أيوه تمام العنوان مظبوط أكد الأوردر")
        after = self.svc.order_repo.get_by_id(order.id)
        self.assertEqual(after.status, OrderStatus.CONFIRMED)
        self.assertEqual(res["event"], "whatsapp_confirmed")
        self.assertLess(after.risk_score, order.risk_score)

    def test_whatsapp_cancellation_raises_risk(self):
        order = self._routed_whatsapp_order(name="أحمد", address="القاهرة")
        res = self._customer_says(order, "لا مش عايز الأوردر الغي الطلب")
        after = self.svc.order_repo.get_by_id(order.id)
        self.assertEqual(after.status, OrderStatus.CANCELLED)
        self.assertEqual(res["event"], "cancelled")
        self.assertGreater(after.risk_score, order.risk_score)

    def test_question_without_decision_only_gets_small_responsiveness_bonus_once(self):
        order = self._routed_whatsapp_order(name="أحمد", address="القاهرة")
        res1 = self._customer_says(order, "بكام الشحن للمنوفية؟")
        self.assertEqual(res1["event"], "customer_replied")
        score_after_first = self.svc.order_repo.get_by_id(order.id).risk_score
        self.assertEqual(score_after_first, order.risk_score + (-5))
        res2 = self._customer_says(order, "طيب والضمان كام سنة؟")
        self.assertIsNone(res2["event"])  # no further drift for plain questions
        self.assertEqual(self.svc.order_repo.get_by_id(order.id).risk_score, score_after_first)

    def test_orders_without_risk_data_are_left_alone(self):
        legacy = make_order(self.svc, "LEG-1", status=OrderStatus.AWAITING_REPLY)
        self.svc.agent_executor.process_customer_turn(legacy.id, "أيوه أكد")
        res = self.svc.risk_service.reassess_after_whatsapp(legacy.id, previous_status=OrderStatus.AWAITING_REPLY)
        self.assertIsNone(res["event"])
        self.assertEqual(self.svc.order_repo.get_by_id(legacy.id).risk_level, "")


class TestNoResponseFallback(unittest.TestCase):
    def setUp(self):
        self.svc, self.db = build_svc()

    def tearDown(self):
        self.db.close()

    def test_24h_silence_moves_order_to_call_queue_and_raises_risk(self):
        o = make_order(self.svc, "F-1", address=GOOD_ADDRESS)
        self.svc.risk_service.process_new_order(o.id)
        before = self.svc.order_repo.get_by_id(o.id)
        escalated = self.svc.fallback_worker.run_sweep(reference_time=datetime.now(timezone.utc) + timedelta(hours=25))
        after = self.svc.order_repo.get_by_id(o.id)
        self.assertEqual(len(escalated), 1)
        self.assertEqual(after.status, OrderStatus.MANUAL_CALL)
        self.assertEqual(after.contact_channel, "MANUAL_CALL")
        self.assertGreater(after.risk_score, before.risk_score)
        self.assertEqual(escalated[0]["status"], "MANUAL_CALL")

    def test_fallback_worker_still_works_without_risk_service(self):
        from app.workers.fallback_tasks import FallbackManualCallWorker
        o = make_order(self.svc, "F-2")
        worker = FallbackManualCallWorker(config=self.svc.cfg, order_repo=self.svc.order_repo, chat_repo=self.svc.chat_repo)
        worker.run_sweep(reference_time=datetime.now(timezone.utc) + timedelta(hours=25))
        self.assertEqual(self.svc.order_repo.get_by_id(o.id).status, OrderStatus.MANUAL_CALL)


if __name__ == "__main__":
    unittest.main()
