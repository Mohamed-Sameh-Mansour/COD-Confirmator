"""
Hybrid AI Agent Executor (Choice 4C: Primary Google Gemini 2.5 Flash + Automatic Fallback to Groq Llama-3.3-70B + Deterministic Smart Rule Engine for zero-key local testing).
Handles all edge-case state transitions:
- Deduplicated upsell protection (prevents adding upsell multiple times)
- Cancelled order lock & explicit reactivation flow
- Repeated confirmation & post-confirmation address updates
"""
import json
from typing import Any, Dict, List, Optional
import httpx
from app.core.config import Settings, settings
from app.core.logging_config import get_logger, trace_buffer
from app.db.repositories.chat_repo import ChatRepository
from app.db.repositories.knowledge_repo import KnowledgeRepository
from app.db.repositories.order_repo import OrderRepository
from app.models.chat_history import SenderType
from app.models.order import OrderModel, OrderStatus
from app.services.ai_agent.prompts import build_agent_system_prompt
from app.services.ai_agent.rag_service import HybridRAGService
from app.services.ai_agent.tools import AgentToolkit

logger = get_logger("app.services.ai_agent.agent_executor")


class HybridAIAgentExecutor:
    """Executes conversational negotiation, RAG Q&A, and guarded tool invocation for COD orders."""

    def __init__(
        self,
        config: Optional[Settings] = None,
        order_repo: Optional[OrderRepository] = None,
        chat_repo: Optional[ChatRepository] = None,
        knowledge_repo: Optional[KnowledgeRepository] = None,
        transport: Optional[httpx.BaseTransport] = None,
    ):
        self.cfg = config or settings
        self.order_repo = order_repo or OrderRepository()
        self.chat_repo = chat_repo or ChatRepository()
        self.knowledge_repo = knowledge_repo or KnowledgeRepository()
        self.rag = HybridRAGService(self.knowledge_repo)
        self.toolkit = AgentToolkit(self.order_repo)
        self.transport = transport

    def _call_gemini_api(self, system_prompt: str, transcript: List[Dict[str, str]], user_message: str) -> Optional[Dict[str, Any]]:
        """Calls Google Gemini REST API (Free Tier via Google AI Studio)."""
        if not self.cfg.GEMINI_API_KEY:
            return None
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.cfg.GEMINI_MODEL}:generateContent?key={self.cfg.GEMINI_API_KEY}"
        contents = []
        for turn in transcript[-10:]:
            role = "user" if turn["role"] == "user" else "model"
            contents.append({"role": role, "parts": [{"text": turn["content"]}]})
        if not contents or contents[-1]["role"] != "user":
            contents.append({"role": "user", "parts": [{"text": user_message}]})

        payload = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
        }
        try:
            with httpx.Client(transport=self.transport, timeout=15.0) as client:
                resp = client.post(url, json=payload)
                if resp.status_code >= 400:
                    logger.warning(f"Gemini API returned HTTP {resp.status_code}, triggering Groq fallback.")
                    return None
                data = resp.json()
                raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
                parsed = json.loads(raw_text)
                parsed["provider"] = f"gemini ({self.cfg.GEMINI_MODEL})"
                return parsed
        except Exception as exc:
            logger.warning(f"Gemini API call failed ({exc}), triggering Groq fallback.")
            return None

    def _call_groq_llm_api(self, system_prompt: str, transcript: List[Dict[str, str]], user_message: str) -> Optional[Dict[str, Any]]:
        """Calls Groq OpenAI-compatible Chat Completions API (Llama-3.3-70b-versatile Free Tier)."""
        if not self.cfg.GROQ_API_KEY:
            return None
        url = "https://api.groq.com/openai/v1/chat/completions"
        messages = [{"role": "system", "content": system_prompt}]
        for turn in transcript[-10:]:
            messages.append({"role": turn["role"], "content": turn["content"]})
        if not messages or messages[-1]["role"] != "user":
            messages.append({"role": "user", "content": user_message})

        payload = {
            "model": self.cfg.GROQ_LLM_MODEL,
            "messages": messages,
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
        }
        headers = {"Authorization": f"Bearer {self.cfg.GROQ_API_KEY}", "Content-Type": "application/json"}
        try:
            with httpx.Client(transport=self.transport, timeout=15.0) as client:
                resp = client.post(url, headers=headers, json=payload)
                if resp.status_code >= 400:
                    logger.warning(f"Groq LLM API returned HTTP {resp.status_code}.")
                    return None
                data = resp.json()
                raw_text = data["choices"][0]["message"]["content"]
                parsed = json.loads(raw_text)
                parsed["provider"] = f"groq ({self.cfg.GROQ_LLM_MODEL})"
                return parsed
        except Exception as exc:
            logger.warning(f"Groq LLM call failed ({exc}).")
            return None

    def _smart_egyptian_nlu_engine(
        self,
        order: OrderModel,
        user_message: str,
        rag_context: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        Built-in Egyptian Arabic NLU & Tool Decision Engine with full Edge-Case & State-Machine Protection.
        """
        norm = HybridRAGService.normalize_arabic(user_message)
        has_upsell_already = any(item.is_upsell for item in order.cart_items)

        # Edge Case 0: Check if order is currently CANCELLED
        reactivate_keywords = ["اعاده تفعيل", "فعل الطلب", "رجع الطلب", "رجع الاوردر", "عايز الطلب تاني", "استرجاع الطلب الملغي", "reactivate"]
        wants_reactivation = any(HybridRAGService.normalize_arabic(k) in norm for k in reactivate_keywords)

        if order.status == OrderStatus.CANCELLED:
            if wants_reactivation:
                return {
                    "thought": "العميل يطلب صراحةً إعادة تفعيل الطلب الملغي وتأكيده.",
                    "provider": "local-egyptian-nlu-fallback",
                    "tool_call": {
                        "name": "confirm_order",
                        "arguments": {"updated_address": None, "allow_reactivate": True},
                    },
                    "reply_text": (
                        f"تمت إعادة تفعيل وتأكيد أوردرك رقم {order.store_order_id} بنجاح يا {order.customer_name}! 🎉 "
                        f"الإجمالي الحالي {order.total_amount} ج.م وهيتم تجهيزه للشحن على عنوانك ({order.shipping_address})."
                    ),
                }
            # If user sends confirm or upsell while order is CANCELLED without asking to reactivate
            return {
                "thought": "الطلب ملغي حالياً، لا يمكن تأكيده أو إضافة عروض عليه إلا إذا طلب العميل إعادة تفعيله صراحةً.",
                "provider": "local-egyptian-nlu-fallback",
                "tool_call": None,
                "reply_text": (
                    f"يا {order.customer_name}، الطلب رقم {order.store_order_id} تم إلغاؤه بالفعل بناءً على طلبك السابق. "
                    f"لو حابب نرجع نفعل الأوردر من جديد، اكتبلي (فعل الطلب) وهنأكدهولك فوراً!"
                ),
            }

        # 1. Check for Cancellation Intent (even if previously confirmed)
        cancel_keywords = ["الغي", "الغاء", "مش عايز", "تراجع", "متبعتش", "كنسل", "cancel", "لا شكرا مش محتاج"]
        if any(HybridRAGService.normalize_arabic(k) in norm for k in cancel_keywords):
            return {
                "thought": "العميل يطلب إلغاء الأوردر صراحةً.",
                "provider": "local-egyptian-nlu-fallback",
                "tool_call": {
                    "name": "cancel_order",
                    "arguments": {"reason": f"طلب العميل الإلغاء: {user_message}"},
                },
                "reply_text": (
                    f"تم إلغاء الطلب رقم {order.store_order_id} بناءً على رغبتك يا {order.customer_name}. "
                    f"نتشرف بخدمتك في أي وقت قادم إن شاء الله!"
                ),
            }

        # 2. Check for Upsell Acceptance Intent (with Deduplication Check)
        upsell_keywords = ["ضيف", "زود", "موافق علي العرض", "باور بانك", "حقيبه", "ابسل", "upsell", "هات العرض", "تمام ضيفه"]
        if any(HybridRAGService.normalize_arabic(k) in norm for k in upsell_keywords):
            if has_upsell_already:
                return {
                    "thought": "العميل يطلب إضافة عرض الـ Upsell ولكن العرض مضاف بالفعل للطلب (منع التكرار).",
                    "provider": "local-egyptian-nlu-fallback",
                    "tool_call": {
                        "name": "upsell_product",
                        "arguments": {
                            "product_id": "UPSELL-199",
                            "product_name": "عرض الإضافة الذكية بخصم 50%",
                            "unit_price": 199.0,
                            "quantity": 1,
                        },
                    },
                    "reply_text": (
                        f"عرض الإضافة الذكية بخصم 50% مضاف لأوردرك بالفعل يا {order.customer_name} ✅! "
                        f"إجمالي طلبك ثابت زي ما هو ({order.total_amount} ج.م فقط شامل العرض) والأوردر مؤكد وجاهز للشحن."
                    ),
                }
            return {
                "thought": "العميل وافق على إضافة عرض الـ Upsell لأول مرة.",
                "provider": "local-egyptian-nlu-fallback",
                "tool_call": {
                    "name": "upsell_product",
                    "arguments": {
                        "product_id": "UPSELL-199",
                        "product_name": "عرض الإضافة الذكية بخصم 50%",
                        "unit_price": 199.0,
                        "quantity": 1,
                    },
                },
                "reply_text": (
                    f"تمت إضافة عرض الإضافة الذكية بخصم 50% (+199 ج.م) لطلبك بنجاح يا {order.customer_name}! 🎉 "
                    f"الإجمالي الجديد {round(order.total_amount + 199.0, 2)} ج.م وتم تأكيد الأوردر بالكامل."
                ),
            }

        # 3. Check for Upsell Polite Decline (e.g., "لا شكرا خلي الأوردر الأساسي بس")
        decline_upsell_keywords = ["لا خلي الاوردر بس", "مش عايز العرض", "كفايه السماعه", "من غير العرض", "الاوردر الاساسي بس"]
        if any(HybridRAGService.normalize_arabic(k) in norm for k in decline_upsell_keywords):
            return {
                "thought": "العميل رفض عرض الـ Upsell واكتفى بالطلب الأساسي المؤكد.",
                "provider": "local-egyptian-nlu-fallback",
                "tool_call": {
                    "name": "confirm_order",
                    "arguments": {"updated_address": None},
                },
                "reply_text": (
                    f"ولا يهمك يا {order.customer_name}! أوردرك الأساسي مؤكد زي ما هو بإجمالي {order.total_amount} ج.م "
                    f"وهيوصلك في أسرع وقت إن شاء الله. 🚚"
                ),
            }

        # 4. Check for Policy / Shipping / Return Question Intent
        question_keywords = ["بكام الشحن", "مصاريف الشحن", "كام يوم", "معاينه", "استرجاع", "استبدال", "ضمان", "الدفع", "انستا باي", "امتي هيوصل"]
        if any(HybridRAGService.normalize_arabic(k) in norm for k in question_keywords) and rag_context:
            best_policy = rag_context[0]["content"]
            follow_up = (
                "أوردرك مؤكد بالفعل وجاري تجهيزه للشحن!"
                if order.status == OrderStatus.CONFIRMED
                else f"تحب نأكد الأوردر خلاص على عنوانك ({order.shipping_address})؟"
            )
            return {
                "thought": f"العميل يسأل عن سياسة المتجر ({rag_context[0]['topic']})، سأجيبه من الـ RAG.",
                "provider": "local-egyptian-nlu-fallback",
                "tool_call": None,
                "reply_text": f"بخصوص سؤالك يا {order.customer_name}: {best_policy}\n{follow_up}",
            }

        # 5. Check for Address Update + Confirmation Intent
        address_markers = ["العنوان الجديد", "تعديل العنوان", "ابعته علي", "شارع", "برج", "عماره", "شقه", "المنوفيه", "القاهره", "الجيزه", "الاسكندريه"]
        confirm_keywords = ["ايوه", "تمام", "صح", "مظبوط", "اكد", "تاكيد", "موافق", "اوك", "ok", "yes", "ابعت"]

        updated_address = None
        if any(HybridRAGService.normalize_arabic(m) in norm for m in address_markers) and len(user_message.strip()) > 12:
            updated_address = user_message.strip()

        if updated_address or any(HybridRAGService.normalize_arabic(k) in norm for k in confirm_keywords):
            if order.status == OrderStatus.CONFIRMED and not updated_address:
                upsell_hint = (
                    ""
                    if has_upsell_already
                    else "\nولو حابب تضيف (عرض الإضافة الذكية بخصم 50% بـ 199 ج.م فقط) اكتبلي (ضيف العرض)."
                )
                return {
                    "thought": "الطلب مؤكد بالفعل، سأطمئن العميل بدون تكرار عمليات إضافية.",
                    "provider": "local-egyptian-nlu-fallback",
                    "tool_call": {"name": "confirm_order", "arguments": {"updated_address": None}},
                    "reply_text": (
                        f"أوردرك رقم {order.store_order_id} متأكد بالفعل يا {order.customer_name} ✅ "
                        f"بإجمالي {order.total_amount} ج.م وجاري تجهيزه للشحن على ({order.shipping_address}).{upsell_hint}"
                    ),
                }

            upsell_pitch = (
                ""
                if has_upsell_already
                else "\nبالمناسبة، معاك عرض حصري بمناسبة تأكيد الأوردر: تقدر تضيف (عرض الإضافة الذكية بخصم 50% بـ 199 ج.م فقط بدلاً من 400 ج.م) بدون أي مصاريف شحن إضافية، تحب نضيفه للأوردر؟"
            )
            return {
                "thought": "العميل أكد صحة البيانات والعنوان، سأستدعي أداة confirm_order.",
                "provider": "local-egyptian-nlu-fallback",
                "tool_call": {
                    "name": "confirm_order",
                    "arguments": {"updated_address": updated_address},
                },
                "reply_text": (
                    f"تم تأكيد أوردرك بنجاح يا {order.customer_name} وهيتم تجهيزه للشحن فوراً! 🚚{upsell_pitch}"
                ),
            }

        # 6. Default Polite Clarification
        extra_info = f" ({rag_context[0]['content']})" if rag_context else ""
        return {
            "thought": "رسالة العميل تحتاج توضيح لتأكيد الطلب أو تعديل العنوان.",
            "provider": "local-egyptian-nlu-fallback",
            "tool_call": None,
            "reply_text": (
                f"أهلاً بحضرتك يا {order.customer_name}!{extra_info} "
                f"يا ريت تأكد علينا لو العنوان ({order.shipping_address}) مظبوط عشان نعتمد الأوردر للشحن، أو قولنا لو حابب أي تعديل."
            ),
        }

    def process_customer_turn(
        self,
        order_id: int,
        customer_text: str,
        media_type: str = "text",
        external_message_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Full Stage 2 & Stage 3 Pipeline with state-machine & deduplication protection.
        """
        order = self.order_repo.get_by_id(order_id)

        # Step 1: Save customer message
        self.chat_repo.add_message(
            order_id=order.id,
            sender_type=SenderType.USER,
            message_text=customer_text,
            media_type=media_type,
            external_message_id=external_message_id,
        )

        # Step 2: Retrieve RAG context
        rag_matches = self.rag.search(customer_text, top_k=2, order_id=order.id)
        transcript = self.chat_repo.format_as_llm_transcript(order.id, limit=15)
        system_prompt = build_agent_system_prompt(order, rag_matches)

        trace_buffer.record(
            stage="thinking",
            message=f"Analyzing customer message: '{customer_text[:60]}'",
            order_id=order.id,
            metadata={"media_type": media_type, "rag_chunks": len(rag_matches), "current_status": order.status.value},
        )

        # Step 3: Call Primary LLM (Gemini) -> Secondary LLM (Groq) -> Local NLU
        llm_decision = (
            self._call_gemini_api(system_prompt, transcript, customer_text)
            or self._call_groq_llm_api(system_prompt, transcript, customer_text)
            or self._smart_egyptian_nlu_engine(order, customer_text, rag_matches)
        )

        reply_text = str(llm_decision.get("reply_text") or "شكراً لتواصلك معانا!").strip()

        # Step 4: Execute Tool if requested (with toolkit state & deduplication guards)
        tool_result = None
        tool_call = llm_decision.get("tool_call")
        if isinstance(tool_call, dict) and tool_call.get("name"):
            t_name = tool_call["name"]
            t_args = tool_call.get("arguments") or {}
            if t_name == "confirm_order":
                tool_result = self.toolkit.confirm_order(
                    order.id,
                    updated_address=t_args.get("updated_address"),
                    allow_reactivate=bool(t_args.get("allow_reactivate", False)),
                )
                if tool_result.get("status") == "blocked_cancelled":
                    reply_text = (
                        f"يا {order.customer_name}، الطلب رقم {order.store_order_id} ملغي حالياً. "
                        f"لو حابب نرجع نفعل الأوردر من جديد، اكتبلي (فعل الطلب) وهنأكدهولك فوراً!"
                    )
            elif t_name == "cancel_order":
                tool_result = self.toolkit.cancel_order(
                    order.id, reason=str(t_args.get("reason", "إلغاء بناءً على طلب العميل"))
                )
            elif t_name == "upsell_product":
                tool_result = self.toolkit.upsell_product(
                    order_id=order.id,
                    product_id=str(t_args.get("product_id", "UPSELL-199")),
                    product_name=str(t_args.get("product_name", "عرض الإضافة الذكية بخصم 50%")),
                    unit_price=float(t_args.get("unit_price", 199.0)),
                    quantity=int(t_args.get("quantity", 1)),
                )
                if tool_result.get("status") == "already_added":
                    reply_text = (
                        f"عرض الإضافة الذكية بخصم 50% مضاف لأوردرك بالفعل يا {order.customer_name} ✅! "
                        f"إجمالي طلبك ثابت ({tool_result['new_total_amount']} ج.م فقط شامل العرض) والأوردر مؤكد وجاهز للشحن."
                    )
                elif tool_result.get("status") == "blocked_cancelled":
                    reply_text = (
                        f"يا {order.customer_name}، لا يمكن إضافة العرض لأن الطلب رقم {order.store_order_id} ملغي حالياً. "
                        f"لو حابب تعيد تفعيل الطلب اكتبلي (فعل الطلب) الأول!"
                    )

        # Step 5: Save bot response in Chat_History
        self.chat_repo.add_message(
            order_id=order.id,
            sender_type=SenderType.BOT,
            message_text=reply_text,
            media_type="text",
        )

        updated_order = self.order_repo.get_by_id(order.id)
        return {
            "order_id": updated_order.id,
            "store_order_id": updated_order.store_order_id,
            "order_status": updated_order.status.value,
            "total_amount": updated_order.total_amount,
            "provider": llm_decision.get("provider", "unknown"),
            "thought": llm_decision.get("thought", ""),
            "rag_matches": rag_matches,
            "tool_executed": tool_result,
            "reply_text": reply_text,
        }