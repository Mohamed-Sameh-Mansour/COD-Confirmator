# COD Confirmator — OpenWA AI SaaS Pipeline

**نظام متكامل وجاهز للإنتاج (Production-Ready Modular SaaS) لأتمتة تأكيد طلبات الدفع عند الاستلام (Cash on Delivery) عبر واتساب باللهجة المصرية — يجمع بين تحليل المخاطر (Risk Scoring)، تفريغ البصمات الصوتية، والذكاء الاصطناعي الهجين مع حماية كاملة من حظر الأرقام.**

![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.92%2B-009688?logo=fastapi&logoColor=white)
![Tests](https://img.shields.io/badge/tests-211-brightgreen)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)

---

## الفهرس (Table of Contents)

1. [نظرة عامة والمشكلة التي يعالجها المشروع](#1-نظرة-عامة-والمشكلة-التي-يعالجها-المشروع)
2. [معمارية النظام ودورة حياة الطلب](#2-معمارية-النظام-ودورة-حياة-الطلب)
3. [محرك تقييم المخاطر والتوجيه الذكي](#3-محرك-تقييم-المخاطر-والتوجيه-الذكي)
4. [الذكاء الاصطناعي الهجين، الـ Hybrid RAG، وتفريغ الصوتيات](#4-الذكاء-الاصطناعي-الهجين،-الـ-hybrid-rag،-وتفريغ-الصوتيات)
5. [بروتوكول الحماية من الحظر وتكامل OpenWA](#5-بروتوكول-الحماية-من-الحظر-وتكامل-openwa)
6. [تصميم قاعدة البيانات (Database Schema)](#6-تصميم-قاعدة-البيانات-database-schema)
7. [هيكل المشروع الموديولار](#7-هيكل-المشروع-الموديولار)
8. [التشغيل المحلي للتطوير وأمثلة الاختبار السريع](#8-التشغيل-المحلي-للتطوير-وأمثلة-الاختبار-السريع)
9. [النشر الإنتاجي وتأمين السيرفر](#9-النشر-الإنتاجي-وتأمين-السيرفر)
10. [الاختبارات الآلية (Test Suite)](#10-الاختبارات-الآلية-test-suite)
11. [مرجع واجهة برمجة التطبيقات (API Reference)](#11-مرجع-واجهة-برمجة-التطبيقات-api-reference)

---

## 1. نظرة عامة والمشكلة التي يعالجها المشروع

في التجارة الإلكترونية المعتمدة على الدفع عند الاستلام (**COD**) داخل السوق المصري، يواجه أصحاب المتاجر خسائر مباشرة من ثلاثة محاور:
* **مرتجعات الشحن (RTO):** شحن طلبات لعملاء بتاريخ إلغاءات متكررة أو بعناوين غير واضحة أو أرقام خاطئة.
* **تسرب المبيعات عند التأخير:** تأخر موظفي خدمة العملاء في الاتصال يؤدي لنسيان العميل للطلب أو إلغائه عند الاستلام.
* **حظر أرقام واتساب:** استخدام أدوات غير منضبطة لإرسال رسائل متزامنة بدون فواصل زمنية أو تصفية للعملاء عاليي الخطورة.

يقدم **COD Confirmator** خط إنتاج برمجياً متكاملاً (**Full SaaS Pipeline**) مجاني التكلفة في حزمة الـ AI و الـ STT، يربط متاجر **Shopify** و **WooCommerce** و **Custom JSON / CSV** مع بوابة **[OpenWA](https://github.com/rmyndharis/OpenWA)** لإدارة دورة التأكيد والـ Upsell تلقائياً باللهجة المصرية.

### لقطات من لوحة العمليات (Dashboard Screenshots)

أربع لقطات من لوحة العمليات على `http://localhost:8000/` أثناء سيناريو محاكاة كامل: إجابة الـ Hybrid RAG، ثم الـ Upsell، ثم توجيه طلب عالي الخطورة، وأخيراً إغلاق حلقة المكالمة.

![إجابة الـ Hybrid RAG عن الشحن](docs/screenshots/01-rag-answer.jpg)

**1. إجابة الـ Hybrid RAG عن الشحن:** أسعار ومدد التوصيل لكل محافظة وطريقة الدفع عند الاستلام، وتنزل درجة الخطورة إلى 18.

![قبول عرض الـ Upsell](docs/screenshots/02-upsell.jpg)

**2. قبول عرض الـ Upsell:** خصم 50% على الإضافة (`+199 ج.م`) وإجمالي 1049 ج.م، والطلب ينتقل إلى `CONFIRMED` بنسبة تأكيد 100%.

![توجيه الطلب عالي الخطورة](docs/screenshots/03-high-risk-routing.jpg)

**3. توجيه الطلب عالي الخطورة:** طلب `ORD-904` بخطورة `HIGH` (60) يُوجَّه مباشرة إلى `MANUAL_CALL` بدون إرسال أي رسالة واتساب.

![تسجيل نتيجة المكالمة](docs/screenshots/04-call-outcome.jpg)

**4. تسجيل نتيجة المكالمة:** تأكيد `ORD-902` عبر `call-outcome` ينزل بالخطورة من 31 إلى 1 (`LOW`).


## 2. معمارية النظام ودورة حياة الطلب

```mermaid
flowchart TD
    A["Shopify / WooCommerce / JSON / CSV"] -->|"HMAC-SHA256 + Phone Normalization"| B["StoreAdapterFactory"]
    B --> C["RiskEngine (0 - 100 Score)"]
    C -->|"HIGH Risk >= 50"| D["MANUAL_CALL Queue (No WhatsApp Sent)"]
    C -->|"LOW / MEDIUM Risk < 50"| E["ThrottleTaskWorker (15-30s Jitter, 20 msg/hr)"]
    E --> F["OpenWA Welcome Message (AWAITING_REPLY)"]
    F -->|"Text Reply"| G["HybridAIAgentExecutor"]
    F -->|"Voice Note (PTT)"| H["Groq Whisper-Large-V3 STT"] --> G
    F -->|"No Reply >= 6h"| I["AntiGhostingWorker (1 Reminder Only)"]
    I -->|"No Reply >= 24h"| J["FallbackManualCallWorker -> MANUAL_CALL"]
    G -->|"RAG: BM25 + Char N-Gram"| K["Store_Knowledge"]
    G --> L{"AgentToolkit Guards"}
    L -->|"confirm_order()"| M["CONFIRMED"]
    L -->|"upsell_product() (Max 1x)"| M
    L -->|"cancel_order()"| N["CANCELLED"]
    D --> O["Operations CRM: /call-outcome"]
    J --> O
```

### حالات الطلب (Order Lifecycle States)
| الحالة | متى ينتقل إليها الطلب؟ | التأثير على التقارير والعمليات |
| :--- | :--- | :--- |
| **`PENDING_CONTACT`** | فور استلام الطلب من المتجر قبل التوجيه. | حالة ابتدائية مؤقتة. |
| **`AWAITING_REPLY`** | بعد إرسال رسالة الترحيب عبر OpenWA (للعملاء `LOW`/`MEDIUM`). | يدخل تحت مراقبة فحص الـ 6 ساعات والـ 24 ساعة. |
| **`CONFIRMED`** | تأكيد العميل عبر واتساب (`confirm_order` / `upsell_product`) أو عبر مكالمة (`call-outcome`). | يُحسب في `confirmed_revenue` ويُجهز للشحن. |
| **`MANUAL_CALL`** | تحويل مباشر للطلبات `HIGH` Risk، أو تلقائياً بعد مرور 24 ساعة صمت. | يظهر في طابور الاتصال اليدوي لفريق خدمة العملاء. |
| **`CANCELLED`** | رفض العميل عبر واتساب (`cancel_order`) أو في المكالمة (`cancelled`/`wrong_number`). | يُستبعد من `total_pipeline_value` ومن `confirmed_revenue`، ولا يقبل التأكيد إلا بإعادة تفعيل صريحة. |

---

## 3. محرك تقييم المخاطر والتوجيه الذكي

يعمل `RiskEngine` (`app/services/risk/risk_engine.py`) كفلتر استباقي قبل إرسال أي رسالة واتساب لحماية شريحة الإرسال وتقليل المرتجعات:

### أوزان حساب المخاطر عند إنشاء الطلب (`0 – 100`)
| المعيار | الشرط | النقاط المضافة / المخصومة |
| :--- | :--- | :--- |
| **سجل العميل (Customer History)** | عميل جديد (أول طلب على هذا الرقم) | `+15` |
| | كل طلب ملغي سابق لنفس الرقم | `+25` للطلب (بحد أقصى `+60`) |
| | كل طلب سابق بدون رد (`MANUAL_CALL` أو صمت) | `+12` للطلب (بحد أقصى `+30`) |
| | كل طلب مؤكد سابق لنفس الرقم | `-8` للطلب (بحد أقصى `-24`) |
| **جودة العنوان المصري (`0–100`)** | غياب المحافظة/المدينة، الشارع، أو رقم المبنى | حتى `+35` (كلما ارتفعت جودة العنوان قلّت النقاط) |
| **صحة الهاتف والاسم** | رقم موبايل لا يطابق `010/011/012/015` أو اسم افتراضي/قصير | `+15` للهاتف + `+5` للاسم |

### التوجيه والتحديث الديناميكي بعد التواصل (`apply_event`)
* **عتبات التوجيه (قابلة للتعديل في `.env` عبر `RISK_MEDIUM_THRESHOLD` و `RISK_HIGH_THRESHOLD`، وقيمهما الافتراضية 25 و 50):**
  * `LOW` (`< 25`) و `MEDIUM` (`25 – 49`) ← يُوجَّه إلى **WhatsApp**.
  * `HIGH` (`>= 50`) ← يُوجَّه مباشرة إلى **`MANUAL_CALL`** بدون إرسال واتساب.
* **تغير النقاط بعد التفاعل (`EVENT_DELTAS`):**
  * تأكيد في المكالمة (`call_confirmed`): **`-30`** | تأكيد على واتساب (`whatsapp_confirmed`): **`-20`**
  * تصحيح/تأكيد العنوان (`address_verified`): **`-10`** | رد العميل بدون قرار نهائي: **`-5`**
  * طلب معاودة الاتصال (`call_back_later`): **`+5`** | عدم الرد (`no_answer`): **`+15`**
  * إلغاء الطلب (`cancelled`): **`+30`** | رقم خاطئ (`wrong_number`): **`+40`**

---

## 4. الذكاء الاصطناعي الهجين، الـ Hybrid RAG، وتفريغ الصوتيات

### أ. تفريغ البصمات الصوتية (`GroqWhisperSTTService`)
1. عند استقبال رسالة `ptt` أو `audio/*` من OpenWA، يتحقق `OpenWAMediaHandler` من وجود `mediaBase64` أو يحمّل الصوت عبر `mediaUrl`.
2. يفحص `AudioValidator` الصيغة (`.ogg`, `.mp3`, `.wav`, `.m4a`, `.webm`, `.flac`, `.mp4`) والحجم (حد أقصى **25MB**).
3. يُرسل الملف إلى **Groq `whisper-large-v3`** مع تهيئة سياقية باللهجة المصرية (`language="ar"` + `EGYPTIAN_DIALECT_PROMPT`) ليعيد النص في أقل من ثانية.

### ب. محرك البحث الهجين (`HybridRAGService`)
يبحث في جدول `Store_Knowledge` بدون الحاجة لموديلات Embeddings مدفوعة:
* **تطبيع عربي ذكي:** إزالة التشكيل، توحيد (`أ إ آ ٱ` ← `ا`)، (`ى` ← `ي`)، (`ة` ← `ه`)، وتجريد سوابق `ال` و `بال`.
* **معادلة الترتيب الهجينة:** `Score = (BM25 × 0.6) + (Char_3Gram_Cosine × 2.5) + Keyword_Match_Boost (+1.5)`.

### ج. سلسلة التفاوض والاعتمادية (`HybridAIAgentExecutor`)
* **ترتيب التنفيذ:** `Gemini 2.5 Flash` (أساسي) ← عند حدوث خطأ أو تجاوز الحصة يتحول تلقائياً إلى `Groq llama-3.3-70b-versatile` ← مع وجود `Smart Egyptian NLU Engine` لضمان استمرار العمل حتى في غياب المفاتيح أو انقطاع الشبكة.
* **حماية الأدوات (`AgentToolkit`):**
  * **`upsell_product()`:** محمية بفحص `has_upsell_item()` لمنع إضافة العرض الترويجي (`199 ج.م`) أكثر من مرة على نفس الطلب.
  * **`confirm_order()`:** ترفض تأكيد أي طلب حالته `CANCELLED` (`status="blocked_cancelled"`) ما لم يطلب العميل إعادة تفعيله صراحةً (`allow_reactivate=True`).
  * **`cancel_order()`:** تنقل الطلب إلى `CANCELLED` وتسجل السبب في سجل التتبع.

---

## 5. بروتوكول الحماية من الحظر وتكامل OpenWA

1. **حل معرفات الخصوصية (`@lid` Resolution):** تدعم بوابة [OpenWA](https://github.com/rmyndharis/OpenWA) معالجة الرسائل الواردة بمعرّف `@lid` عبر الاستعلام عن رقم الهاتف الحقيقي (`OpenWAClient.resolve_lid_to_phone`) ورفض رسائل المجموعات (`@g.us`) والرسائل الصادرة من نفس الحساب (`fromMe`).
2. **منع الإرسال المتزامن (`ThrottleTaskWorker`):** إدراج تأخير عشوائي بين **15 و 30 ثانية** بين كل رسالة وأخرى، وتحديد سقف **20 رسالة/ساعة** في مرحلة الإحماء الأولى (يؤجل الفائض تلقائياً للساعة التالية).
3. **إدارة الجلسات والـ Webhooks (`OpenWASessionManager`):** يدعم محرك **`whatsapp-web.js`** (~300–500MB RAM، أمان أعلى ضد الحظر) أو **`baileys`** (~30–80MB RAM، خفيف على الموارد)، مع تسجيل الـ Webhook بآلية Idempotent وفلترة رسائل المجموعات.
4. **بروتوكول تجهيز الشريحة (SIM Warm-up):**
   * استخدام شريحة SIM محلية حقيقية (WE / Vodafone / Orange / Etisalat) على هاتف حقيقي مع **WhatsApp Business**.
   * إحماء الرقم لمدة لا تقل عن **7 أيام** بمحادثات طبيعية مع جهات معروفة ومجموعات عامة قبل ربطه بالبوت.

---

## 6. تصميم قاعدة البيانات (Database Schema)

يدعم `DatabaseManager` العمل بـ **SQLite** (وهو ما يعمل به التطبيق افتراضياً، بما في ذلك حاوية `cod-api` في `docker-compose.yml`) أو **PostgreSQL** (متاح عبر `DB_BACKEND=postgresql`، لكن حاوية `postgres` في الملف الحالي مخصصة لبوابة OpenWA وليست قاعدة بيانات التطبيق) مع تنفيذ **Auto-Migration** آمن عند بدء التشغيل:

| الجدول | أهم الأعمدة | الوظيفة |
| :--- | :--- | :--- |
| **`Orders`** | `id`, `store_order_id`, `customer_name`, `customer_phone`, `shipping_address`, `cart_items`, `total_amount`, `status`, `platform`, `reminder_sent`, `risk_score`, `risk_level`, `risk_reasons`, `contact_channel`, `initial_risk_score`, `created_at`, `updated_at` | حفظ بيانات الطلب، عناصر السلة والسعر، الحالة، وتفاصيل تقييم المخاطر وقناة التواصل. |
| **`Chat_History`** | `message_id`, `order_id`, `sender_type` (`user`/`bot`/`system`), `message_text`, `media_type` (`text`/`audio`), `external_message_id`, `timestamp` | حفظ سياق المحادثة للـ LLM ومنع تكرار معالجة نفس رسالة الـ Webhook (`external_message_id`). |
| **`Store_Knowledge`** | `id`, `topic`, `content`, `keywords`, `category`, `metadata`, `updated_at` | تخزين سياسات الشحن والاسترجاع والدفع وعروض الـ Upsell لنظام الـ Hybrid RAG. |

---

## 7. هيكل المشروع الموديولار

```text
COD-Confirmator/
├── app/
│   ├── core/                    # config.py, security.py, exceptions.py, logging_config.py
│   ├── models/                  # order.py, chat_history.py, store_knowledge.py
│   ├── db/
│   │   ├── session.py           # Dual SQLite/PostgreSQL Manager + Auto-Migration
│   │   └── repositories/        # order_repo.py, chat_repo.py, knowledge_repo.py
│   ├── schemas/                 # store_webhook.py, whatsapp_webhook.py
│   ├── services/
│   │   ├── store_adapters/      # base, shopify, woocommerce, custom_json, csv, adapter_factory
│   │   ├── risk/                # risk_engine.py, risk_service.py
│   │   ├── openwa/              # client.py, session_manager.py, media_handler.py
│   │   ├── audio/               # audio_validator.py, groq_stt.py
│   │   └── ai_agent/            # rag_service.py, prompts.py, tools.py, agent_executor.py
│   ├── workers/                 # celery_app.py, throttle_tasks.py, anti_ghosting_tasks.py, fallback_tasks.py
│   ├── api/
│   │   ├── deps.py              # ServiceContainer (Dependency Injection)
│   │   └── v1/endpoints/        # store_webhooks.py, whatsapp_webhooks.py, orders_admin.py, health.py
│   ├── frontend/templates/      # dashboard.html (CSS/JS مضمّنة)
│   └── main.py                  # FastAPI App + Dashboard Route (`/`)
├── tests/                       # 211 اختباراً across phase1, phase2, phase3, phase4
├── scripts/                     # seed_knowledge.py, init_openwa_session.py, run_scheduler.py, run_all_tests.py
├── sample_data/                 # sample_orders_egypt.csv, sample_shopify_webhook.json
├── docs/                        # ARCHITECTURE_AND_CODE_GUIDE.md, TESTING_AND_DEBUG_REPORT.md
├── Dockerfile
├── docker-compose.yml           # cod-api + openwa-api + postgres + redis + scheduler
├── .dockerignore
├── .gitignore
├── .env.example
└── requirements.txt
```

---

## 8. التشغيل المحلي للتطوير وأمثلة الاختبار السريع

**المتطلبات المسبقة:** Python **3.11** (وهي نسخة صورة الـ Docker الرسمية) لتشغيل البيئة الافتراضية، أو Docker + Docker Compose لمسار الحاويات في القسم 9.

```bash
# 1. استنساخ المستودع وتجهيز البيئة الافتراضية
git clone https://github.com/Mohamed-Sameh-Mansour/COD-Confirmator.git
cd COD-Confirmator
python -m venv venv
venv\Scripts\activate          # على Windows
# source venv/bin/activate     # على Linux / macOS

# 2. تثبيت المتطلبات وتجهيز الإعدادات
pip install -r requirements.txt
cp .env.example .env

# 3. تشغيل حزمة الاختبارات الكاملة (211 اختباراً)
python scripts/run_all_tests.py

# 4. تشغيل السيرفر المحلي
uvicorn app.main:app --reload --port 8000
```

* **لوحة العمليات (SaaS Dashboard):** `http://localhost:8000/`
* **توثيق Swagger التفاعلي:** `http://localhost:8000/docs`

### أمثلة سريعة عبر `curl`

**1. إرسال طلب Custom JSON (يتم حساب المخاطر وتوجيهه تلقائياً):**
```bash
curl -X POST "http://localhost:8000/api/webhooks/store?platform=custom_json" \
  -H "Content-Type: application/json" \
  -d '{
    "store_order_id": "ORD-2026-1",
    "customer_name": "محمد سامح منصور",
    "customer_phone": "01012345678",
    "shipping_address": "15 شارع الجلاء البحري، شبين الكوم، المنوفية",
    "product_name": "سماعة محيطية جيمنج RGB",
    "unit_price": 850,
    "quantity": 1
  }'
```

**2. تسجيل نتيجة مكالمة هاتفية لطلب في طابور `MANUAL_CALL`:**
```bash
curl -X POST http://localhost:8000/api/v1/orders/1/call-outcome \
  -H "Content-Type: application/json" \
  -d '{"outcome": "confirmed", "updated_address": "برج النور، شارع الجلاء، شبين الكوم"}'
```

---

## 9. النشر الإنتاجي وتأمين السيرفر

### أ. خطوات التشغيل عبر `Docker Compose`
1. جهز ملف `.env` الإنتاجي بالقيم الحقيقية (`ENVIRONMENT` و `DEBUG` مضبوطان بالفعل داخل `docker-compose.yml`، فلا حاجة لضبطهما هنا):
   ```env
   DEV_MODE_SKIP_SIGNATURE="false"
   OPENWA_MOCK_MODE="false"

   SECRET_KEY="ضع_مفتاحاً_عشوائياً_طويلاً_هنا"
   GEMINI_API_KEY="مفتاح_Google_AI_Studio_المجاني"
   GROQ_API_KEY="مفتاح_GroqCloud_المجاني"

   SHOPIFY_WEBHOOK_SECRET="..."
   WOOCOMMERCE_WEBHOOK_SECRET="..."
   OPENWA_WEBHOOK_SECRET="..."
   ```
2. شغّل الحاويات (`cod-api`, `openwa-api`, `postgres`, `redis`, `scheduler`):
   ```bash
   docker compose up -d --build
   ```
3. استخرج مفتاح `OPENWA_API_KEY` وأضفه في `.env` ثم أعد تشغيل `cod-api` وسجل الـ Webhook:
   ```bash
   docker exec openwa-api cat /app/data/.api-key
   python scripts/init_openwa_session.py --webhook-url http://cod-api:8000/api/whatsapp/incoming
   ```
4. افتح `http://localhost:2785` وامسح رمز الـ **QR** بهاتف الـ WhatsApp Business (المنفذ مربوط بـ `127.0.0.1` على السيرفر فقط، فعلى سيرفر بعيد استخدم SSH tunnel مثل `ssh -L 2785:localhost:2785 user@server`).

### ب. قائمة تدقيق الأمان قبل الإطلاق العام (Production Checklist)
* تفعيل `DEV_MODE_SKIP_SIGNATURE="false"` لرفض أي Webhook بدون توقيع `HMAC-SHA256` سليم.
* حماية مسارات الإدارة ولوحة التحكم (`/`, `/api/v1/*`) خلف Reverse Proxy (Nginx / Caddy) بمصادقة Basic Auth أو VPN.
* تعطيل أو حجب مسار `POST /api/v1/orders/reset-demo` في بيئة الإنتاج العام.
* صورة `cod-api` تعمل أصلاً بمستخدم غير جذري (`appuser`) وفيها `HEALTHCHECK` على `/health`؛ احتفظ بالاثنين عند أي تعديل على `Dockerfile`.

---

## 10. الاختبارات الآلية (Test Suite)

تم بناء **211 اختباراً آلياً** مقسمة على 4 مراحل تغطي كافة الملفات وحالات الحواف النادرة:

| المرحلة | مسار الاختبارات | عدد الاختبارات | ما تغطيه |
| :--- | :--- | :---: | :--- |
| **Phase 1** | `tests/phase1_core_and_db/test_phase1.py` | **48** | الإعدادات، أمان `HMAC-SHA256`، تطبيع الموبايل المصري، قاعدة البيانات، والـ Repositories. |
| **Phase 2** | `tests/phase2_adapters_and_services/test_phase2.py` | **66** | محولات Shopify/WooCommerce/JSON/CSV، عميل OpenWA وحل `@lid`، Groq STT، الـ Hybrid RAG، ووكيل الذكاء الاصطناعي. |
| **Phase 3** | `tests/phase3_workers_api_and_e2e/test_phase3.py` | **65** | الطوابير (Throttle/6h/24h)، نقاط الـ API، وصفحة الداشبورد على المسار `/` فقط، و18 اختباراً لحالات الحواف النادرة. |
| **Phase 4** | `tests/phase4_risk_scoring/test_phase4.py` | **32** | محرك المخاطر، التوجيه التلقائي، تسجيل نتائج المكالمات، والترحيل التلقائي لقاعدة البيانات. |

شغّل الحزمة عبر `python scripts/run_all_tests.py` (تعتمد على `unittest` من المكتبة القياسية، فلا حاجة لتثبيت `pytest`)، وسيطبع السكربت سطراً ختامياً بالصيغة `TOTAL TESTS RUN: 211 | FAILURES: 0 | ERRORS: 0`.

---

## 11. مرجع واجهة برمجة التطبيقات (API Reference)

| الطريقة | المسار | الوظيفة |
| :--- | :--- | :--- |
| `GET` | `/` | تقديم واجهة لوحة العمليات (`dashboard.html`) |
| `GET` | `/health` | فحص صحة النظام، نوع قاعدة البيانات، محرك OpenWA، ووضع الطوابير، مع قائمة بأي مشاكل في الإعدادات (`config_issues`) |
| `POST` | `/api/webhooks/store` | استقبال طلب واحد أو دفعة من Shopify / WooCommerce / Custom JSON |
| `POST` | `/api/webhooks/store/csv` | استيراد دفعات طلبات بصيغة CSV (ملف أو نص) |
| `POST` | `/api/whatsapp/incoming` | استقبال الرسائل النصية والبصمات الصوتية من OpenWA |
| `GET` | `/api/v1/dashboard/summary` | جلب مؤشرات الأداء، توزيع المخاطر، الطلبات، وسجل التتبع |
| `GET` | `/api/v1/orders` | استعراض الطلبات مع إمكانية التصفية حسب الحالة |
| `GET` | `/api/v1/orders/{order_id}` | تفاصيل الطلب وسجل المحادثة الكامل وتفكير الوكيل |
| `PATCH` | `/api/v1/orders/{order_id}/status` | تغيير حالة الطلب يدوياً من لوحة العمليات |
| `POST` | `/api/v1/orders/{order_id}/call-outcome` | تسجيل نتيجة المكالمة الهاتفية وتحديث السكور والعنوان |
| `POST` | `/api/v1/orders/reset-demo` | تصفير الطلبات والمحادثات وسجل التتبع (للتجربة فقط - يُحجب في الإنتاج) |
| `GET` / `POST` | `/api/v1/knowledge` | عرض وإضافة/تحديث سياسات المتجر (`Store_Knowledge`) |
| `POST` | `/api/v1/workers/run-anti-ghosting` | تشغيل فحص الـ 6 ساعات (يدعم `?simulate_hours=7`) |
| `POST` | `/api/v1/workers/run-fallback-escalation` | تشغيل تصعيد الـ 24 ساعة (يدعم `?simulate_hours=25`) |

---

## التوثيق الإضافي

* **الدليل المعماري وشرح الكود وربط الـ APIs المجانية:** [docs/ARCHITECTURE_AND_CODE_GUIDE.md](docs/ARCHITECTURE_AND_CODE_GUIDE.md)
* **تقرير الاختبارات الشامل وسجل حل المشكلات البرمجية:** [docs/TESTING_AND_DEBUG_REPORT.md](docs/TESTING_AND_DEBUG_REPORT.md)
