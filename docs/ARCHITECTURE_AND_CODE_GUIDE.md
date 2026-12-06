# الدليل المعماري وشرح الكود وربط الـ APIs المجانية (Architecture & Code Guide)

هذا الدليل يشرح بالتفصيل المعمارية البرمجية لمشروع **COD Confirmator V3.0 (OpenWA Edition)**، ولماذا تم تقسيم كل فولدر وملف بهذه الطريقة، وكيف تضبط مفاتيح الـ API المجانية لتشغيله على بيئتك المحلية (`venv`) أو عبر `Docker`.

---

## 1. هيكلة المشروع الموديولار (Modular Folder & File Structure)

```text
cod_confirmator_v3/
├── app/
│   ├── core/
│   │   ├── config.py              # إدارة جميع متغيرات البيئة (.env) والتحقق من صحتها
│   │   ├── security.py            # التحقق من توقيعات HMAC-SHA256 وتطبيع أرقام الموبايل المصرية
│   │   ├── exceptions.py          # استثناءات النظام الموحدة وأكواد HTTP الخاصة بها
│   │   └── logging_config.py      # مسجل الأحداث وحافظة سجل تفكير الوكيل (AgentTraceBuffer)
│   ├── models/
│   │   ├── order.py               # نموذج جدول Orders وحالات الطلب وعناصر السلة (CartItem)
│   │   ├── chat_history.py        # نموذج جدول Chat_History لحفظ ذاكرة المحادثات النصية والصوتية
│   │   └── store_knowledge.py     # نموذج جدول Store_Knowledge لسياسات المتجر وعروض الـ Upsell
│   ├── db/
│   │   ├── session.py             # محرك قاعدة البيانات المزدوج (SQLite للـ venv + PostgreSQL للبرودكشن)
│   │   └── repositories/
│   │       ├── order_repo.py      # عمليات الإضافة والتحديث وحساب الإحصائيات لجدول Orders
│   │       ├── chat_repo.py       # عمليات حفظ واسترجاع سجل المحادثات ومنع تكرار الرسائل
│   │       └── knowledge_repo.py  # إدارة سياسات المتجر والبيانات الافتراضية المصرية
│   ├── schemas/
│   │   ├── store_webhook.py       # مخططات التحقق من بيانات المتاجر (Pydantic Schemas)
│   │   └── whatsapp_webhook.py    # مخططات التحقق من رسائل وأحداث OpenWA
│   ├── services/
│   │   ├── store_adapters/        # محولات المتاجر (Adapter Pattern)
│   │   │   ├── base_adapter.py
│   │   │   ├── shopify_adapter.py
│   │   │   ├── woocommerce_adapter.py
│   │   │   ├── custom_json_adapter.py
│   │   │   ├── csv_adapter.py
│   │   │   └── adapter_factory.py
│   │   ├── openwa/                # خدمات الربط مع بوابة OpenWA
│   │   │   ├── client.py          # إرسال رسائل الترحيب والتذكير والردود عبر OpenWA REST API
│   │   │   ├── session_manager.py # إدارة الجلسة (whatsapp-web.js / baileys) والـ QR والـ Webhooks
│   │   │   └── media_handler.py   # استخراج وتحميل البصمات الصوتية (Voice Notes) من الواتساب
│   │   ├── audio/                 # خدمات الصوتيات
│   │   │   ├── audio_validator.py # فحص صيغة وحجم الملف الصوتي قبل الإرسال (بحد أقصى 25MB)
│   │   │   └── groq_stt.py        # تفريغ البصمات الصوتية باللهجة المصرية عبر Groq Whisper-Large-V3
│   │   └── ai_agent/              # خدمات الذكاء الاصطناعي والـ RAG
│   │       ├── rag_service.py     # محرك البحث الهجين (BM25 + Character N-Gram Vector Similarity)
│   │       ├── prompts.py         # هندسة الأوامر (System Prompt) للبائع المصري الذكي
│   │       ├── tools.py           # الأدوات الثلاث: confirm_order, cancel_order, upsell_product
│   │       └── agent_executor.py  # المشغل الهجين: Gemini 2.5 Flash -> Groq Llama-3.3 -> Local NLU
│   ├── workers/                   # نظام الطوابير والحماية من الحظر (Anti-Ban Queue System)
│   │   ├── celery_app.py          # مشغل المهام المزدوج (Celery + Redis أو LocalQueue للـ venv)
│   │   ├── throttle_tasks.py      # منظم الإرسال بفواصل عشوائية (15-30 ثانية) وحد أقصى 20 رسالة/ساعة
│   │   ├── anti_ghosting_tasks.py # مهمة التذكير التلقائي بعد 6 ساعات من عدم الرد (مرة واحدة فقط)
│   │   └── fallback_tasks.py      # مهمة تحويل الطلب إلى MANUAL_CALL بعد 24 ساعة بدون رد
│   ├── api/
│   │   ├── deps.py                # حقن الاعتماديات (Dependency Injection Container)
│   │   └── v1/endpoints/
│   │       ├── store_webhooks.py  # استقبال طلبات المتاجر ورفع ملفات الـ CSV
│   │       ├── whatsapp_webhooks.py # استقبال رسائل وبصمات صوت العميل من OpenWA
│   │       ├── orders_admin.py    # واجهات لوحة التحكم والإحصائيات وإدارة السياسات
│   │       └── health.py          # فحص صحة النظام
│   ├── frontend/
│   │   └── templates/
│   │       └── dashboard.html     # واجهة SaaS مبنية بمكونات مستوحاة من Beautiful UI
│   └── main.py                    # نقطة انطلاق تطبيق FastAPI
├── tests/                         # 151 اختباراً مقسمة على 3 مراحل
├── scripts/                       # سكربتات مساعدة لتهيئة البيانات وربط OpenWA وتشغيل الاختبارات
├── sample_data/                   # ملفات CSV و JSON جاهزة للتجربة الفورية
├── docs/                          # تقارير الاختبارات والدليل المعماري
├── .env.example
├── .gitignore
├── requirements.txt
├── Dockerfile
└── docker-compose.yml
```

---

## 2. كيف تحصل على مفاتيح الـ API المجانية 100% وأين تضعها في ملف `.env`؟

المشروع مصمم ليعمل **مجاناً بالكامل (Zero Cost)**، بل ويعمل أيضاً في وضع المحاكاة الذكي (Local Simulation Mode) فور فتحه على VS Code حتى قبل أن تضع المفاتيح. ولربطه بالخدمات الحقيقية المجانية، اتبع الآتي:

### أولاً: مفتاح Groq السحابي المجاني (`GROQ_API_KEY`) — للصوتيات والـ LLM الاحتياطي
1. ادخل على موقع [GroqCloud Console](https://console.groq.com/keys) وسجل حساباً مجانياً.
2. اضغط **Create API Key** وانسخ المفتاح الذي يبدأ بـ `gsk_...`.
3. افتح ملف `.env` وضع المفتاح في:
   ```env
   GROQ_API_KEY="gsk_your_free_key_here"
   ```
   * **فائدته:** يقوم بتشغيل موديل `whisper-large-v3` لتفريغ البصمات الصوتية المصرية في أقل من ثانية مجاناً، كما يعمل كوكيل ذكاء اصطناعي احتياطي (`llama-3.3-70b-versatile`) في حال انتهاء الباقة اليومية المجانية لـ Gemini.

### ثانياً: مفتاح Google Gemini المجاني (`GEMINI_API_KEY`) — للوكيل الأساسي
1. ادخل على [Google AI Studio](https://aistudio.google.com/app/apikey).
2. اضغط **Create API Key** وانسخ المفتاح الذي يبدأ بـ `AIza...`.
3. افتح ملف `.env` وضع المفتاح في:
   ```env
   GEMINI_API_KEY="AIzaSy_your_free_key_here"
   ```

### ثالثاً: بوابة الواتساب المجانية مفتوحة المصدر [OpenWA](https://github.com/rmyndharis/OpenWA)
1. لتشغيل بوابة OpenWA محلياً عبر Docker:
   ```bash
   git clone https://github.com/rmyndharis/OpenWA.git
   cd OpenWA
   docker compose -f docker-compose.dev.yml up -d
   ```
2. استخرج مفتاح الـ API الذي ولّده OpenWA تلقائياً:
   ```bash
   docker exec openwa-api cat /app/data/.api-key
   ```
3. ضع المفتاح في ملف `.env` الخاص بمشروعنا وغيّر `OPENWA_MOCK_MODE` إلى `false`:
   ```env
   OPENWA_BASE_URL="http://localhost:2785"
   OPENWA_API_KEY="ضع_مفتاح_أوبن_واتساب_هنا"
   OPENWA_ENGINE_TYPE="whatsapp-web.js"   # أو baileys لتوفير الرامات
   OPENWA_MOCK_MODE="false"
   ```
4. شغّل سكربت التهيئة لإنشاء الجلسة وتسجيل الـ Webhook تلقائياً:
   ```bash
   python scripts/init_openwa_session.py --webhook-url http://host.docker.internal:8000/api/whatsapp/incoming
   ```
5. افتح لوحة تحكم OpenWA على `http://localhost:2785` وامسح رمز الـ QR بتطبيق WhatsApp Business بعد تنفيذ خطوات الإحماء (Warm-up Protocol).

---

## 3. خطوات التشغيل على جهازك في Virtual Environment (`venv`)

```bash
# 1. فك ضغط المشروع والدخول للفولدر
cd cod_confirmator_v3

# 2. إنشاء وتفعيل الـ Virtual Environment
python -m venv venv
# على ويندوز:
venv\Scripts\activate
# على لينكس أو ماك:
source venv/bin/activate

# 3. تثبيت المتطلبات
pip install -r requirements.txt

# 4. تشغيل جميع الاختبارات (151 اختباراً) للتأكد من سلامة كل ملف
python scripts/run_all_tests.py

# 5. تشغيل السيرفر ولوحة تحكم Beautiful UI SaaS Dashboard
uvicorn app.main:app --reload --port 8000
```
* بعد التشغيل، افتح المتصفح على:
  * **لوحة التحكم التفاعلية (Beautiful UI Dashboard):** `http://localhost:8000/`
  * **توثيق الـ API التفاعلي (Swagger UI):** `http://localhost:8000/docs`

---

## Phase 4 — Risk Scoring & Smart Routing

### الملفات الجديدة
| الملف | الوظيفة |
|---|---|
| `app/services/risk/risk_engine.py` | حساب الريسك (0–100) وتعديله بعد كل حدث. منطق صافي بدون قاعدة بيانات. |
| `app/services/risk/risk_service.py` | يربط المحرك بالأوردرات: `process_new_order` / `record_call_outcome` / `reassess_after_whatsapp` / `record_no_response`. |
| `tests/phase4_risk_scoring/test_phase4.py` | اختبارات المحرك والتوجيه والمكالمات والواتساب والـ migration. |

### التعديلات على الملفات الحالية
* `core/config.py`: إعدادات `RISK_MEDIUM_THRESHOLD` / `RISK_HIGH_THRESHOLD`.
* `models/order.py` + `db/session.py`: أعمدة `risk_score, risk_level, risk_reasons, initial_risk_score, contact_channel, risk_updated_at` (تُضاف تلقائياً لقاعدة البيانات القديمة عند التشغيل عبر `migrate_risk_columns`).
* `db/repositories/order_repo.py`: `get_customer_history()` و `update_risk()` و `risk_breakdown` في الـ metrics.
* `api/v1/endpoints/store_webhooks.py`: بدل إرسال الواتساب لكل الأوردرات صار `risk_service.process_new_order()` هو من يقرر.
* `api/v1/endpoints/whatsapp_webhooks.py`: إعادة تقييم الريسك بعد كل دور للـ AI agent.
* `api/v1/endpoints/orders_admin.py`: endpoint جديد `POST /api/v1/orders/{id}/call-outcome`.
* `workers/fallback_tasks.py`: يرفع الريسك عند التحويل لـ `MANUAL_CALL` بعد 24 ساعة.
* `api/deps.py`: تسجيل `risk_service` في الـ container.
* `frontend/templates/dashboard.html`: عمود الريسك/القناة، توزيع الريسك، فلاتر الريسك، تفاصيل أسباب الريسك للطلب المختار، واختيار نتيجة المكالمة.
