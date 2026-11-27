# COD Confirmator V3.0 (OpenWA Edition) — Full SaaS Pipeline

نظام متكامل وجاهز للإنتاج (Production-Ready Modular SaaS) لتأكيد طلبات الدفع عند الاستلام (Cash on Delivery) عبر الواتساب باللهجة المصرية، مبني وفق مواصفات `COD Confirmator V3.0` وبالتكامل مع البوابة مفتوحة المصدر [OpenWA](https://github.com/rmyndharis/OpenWA) ([الموقع الرسمي](https://www.open-wa.org/)).

## المميزات المعمارية الرئيسية
1. **معمارية موديولار بالكامل (100% Modular Architecture):** كل وظيفة مفصولة في فولدر وملف مستقل (`core`, `models`, `db/repositories`, `schemas`, `services/store_adapters`, `services/openwa`, `services/audio`, `services/ai_agent`, `workers`, `api/v1/endpoints`, `frontend`).
2. **دعم متعدد المنصات (Multi-Store Adapter):** يستقبل الطلبات من **Shopify** و **WooCommerce** و **Custom JSON** بالإضافة إلى رفع دفعات **CSV** باللغتين العربية والإنجليزية.
3. **تفريغ البصمات الصوتية باللهجة المصرية (Groq Whisper-Large-V3):** يحمّل البصمات الصوتية (`ptt` / `audio`) من OpenWA ويفرغها لنص مصري دقيق في أقل من ثانية عبر الباقة المجانية لمنصة Groq.
4. **وكيل ذكاء اصطناعي هجين + Hybrid RAG:** يجمع بين **Google Gemini 2.5 Flash** كوكيل أساسي و **Groq Llama-3.3-70B** كبديل تلقائي (Automatic Fallback) مع محرك بحث هجين (BM25 + Character N-Gram Vector Similarity) في جدول `Store_Knowledge`، ومزود بالأدوات الثلاث:
   * `confirm_order()`
   * `cancel_order()`
   * `upsell_product()`
5. **بروتوكول الحماية من الحظر والطوابير (Anti-Ban Protocol & Queue):**
   * `ThrottleTaskWorker`: فاصل زمني عشوائي (15–30 ثانية) بين الرسائل + حد إحماء (15–20 رسالة/ساعة).
   * `AntiGhostingWorker`: إرسال رسالة تذكير واحدة فقط بعد 6 ساعات من عدم الرد.
   * `FallbackManualCallWorker`: تحويل الطلب إلى `MANUAL_CALL` بعد 24 ساعة بدون رد ليتصل به موظف المبيعات هاتفياً.
6. **واجهة SaaS مبنية بمكونات مستوحاة من [Beautiful UI](https://www.beautifului.dev/):** تشمل بطاقات الإحصائيات الحية (Insight Cards)، جدول إدارة الطلبات المزود بفلاتر (Filter & Records Table)، شرائح استدعاء الأدوات والتفكير الحي (Thinking Traces & Tool Call Chips)، ومحاكي محادثات الواتساب والبصمات الصوتية.

## التشغيل السريع على Virtual Environment (`venv`)
```bash
python -m venv venv
source venv/bin/activate  # أو venv\Scripts\activate على ويندوز
pip install -r requirements.txt
python scripts/run_all_tests.py
uvicorn app.main:app --reload --port 8000
```
* راجع الملفين `docs/ARCHITECTURE_AND_CODE_GUIDE.md` و `docs/TESTING_AND_DEBUG_REPORT.md` للشرح التفصيلي الكامل.

## نظام تقييم الريسك والتوجيه الذكي (Risk Scoring & Smart Routing)
عند وصول أي أوردر جديد يحسب النظام نسبة الريسك (0–100) من:
* **سجل العميل** (بنفس رقم الموبايل): أوردرات سابقة مؤكدة / ملغية / لم يرد عليها.
* **جودة بيانات الأوردر**: وضوح العنوان (محافظة/مدينة، شارع، رقم عمارة/علامة مميزة)، صحة رقم الموبايل المصري، اكتمال الاسم.

| المستوى | الافتراضي | التوجيه |
|---|---|---|
| `HIGH` | ≥ 50 | `MANUAL_CALL` — الموظف يتصل يدوياً (ولا تُرسل رسالة واتساب) |
| `MEDIUM` | 25 – 49 | رسالة واتساب |
| `LOW` | < 25 | رسالة واتساب |

الحدود قابلة للتعديل من `.env`: `RISK_MEDIUM_THRESHOLD` و `RISK_HIGH_THRESHOLD`.

**بعد التواصل يُعاد حساب الريسك ويظهر الجديد في الداشبورد:**
* **مكالمة:** الموظف يسجّل النتيجة من الداشبورد (أو `POST /api/v1/orders/{id}/call-outcome` بقيم `confirmed | cancelled | no_answer | wrong_number | call_back_later`، مع `notes` و `updated_address` اختياريين) فيتحدّث الريسك وحالة الأوردر.
* **واتساب:** بعد كل رد من العميل يُعاد التقييم حسب النتيجة (أكّد ↓ / ألغى ↑ / رد بدون قرار ↓ قليلاً).
* **لا رد بعد 24 ساعة:** يتحوّل الأوردر لـ `MANUAL_CALL` ويرتفع الريسك.

الكود في `app/services/risk/` (`risk_engine.py` للحساب الصافي، `risk_service.py` للربط بالتوجيه والـ workers)، والاختبارات في `tests/phase4_risk_scoring/`.
