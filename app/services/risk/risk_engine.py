"""
Risk Scoring Engine (pure logic, no database / network access).

Calculates a 0-100 risk score for a newly created COD order from:
1. Customer history  : previous orders by the same phone (confirmed / cancelled / did not reply).
2. Info & address quality: address clarity (length, governorate/city, street/landmark, building number),
   Egyptian mobile number validity, and customer name completeness.

Levels (thresholds configurable via RISK_MEDIUM_THRESHOLD / RISK_HIGH_THRESHOLD):
    LOW    -> WhatsApp confirmation
    MEDIUM -> WhatsApp confirmation
    HIGH   -> Manual phone call

After the customer is contacted, `apply_event()` shifts the score according to what happened
(confirmed / cancelled / no answer / address verified ...), producing the new level for the dashboard.
"""
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

LEVEL_LOW = "LOW"
LEVEL_MEDIUM = "MEDIUM"
LEVEL_HIGH = "HIGH"

CHANNEL_WHATSAPP = "WHATSAPP"
CHANNEL_MANUAL_CALL = "MANUAL_CALL"

# --- history weights ---
NEW_CUSTOMER_POINTS = 15
CANCELLED_POINTS_EACH, CANCELLED_POINTS_CAP = 25, 60
NO_REPLY_POINTS_EACH, NO_REPLY_POINTS_CAP = 12, 30
CONFIRMED_BONUS_EACH, CONFIRMED_BONUS_CAP = 8, 24

# --- info quality weights ---
MAX_ADDRESS_RISK = 35          # address quality 0 => +35, quality 100 => +0
INVALID_PHONE_POINTS = 15
WEAK_NAME_POINTS = 5

# --- post-contact event deltas (added to the current score) ---
EVENT_DELTAS: Dict[str, int] = {
    "call_confirmed": -30,     # employee talked to the customer and he confirmed
    "whatsapp_confirmed": -20, # customer replied on WhatsApp and confirmed
    "customer_replied": -5,    # customer answered on WhatsApp but no final decision yet
    "cancelled": 30,           # customer cancelled / refused
    "no_answer": 15,           # did not pick up the call, or ignored WhatsApp for 24h
    "wrong_number": 40,        # number is not the customer's
    "call_back_later": 5,      # customer asked to be called again later
    "address_verified": -10,   # address confirmed verbally / corrected by the customer
}
EVENT_LABELS_AR: Dict[str, str] = {
    "call_confirmed": "أكد العميل في المكالمة",
    "whatsapp_confirmed": "أكد العميل على الواتساب",
    "customer_replied": "رد العميل على الواتساب بدون قرار نهائي",
    "cancelled": "العميل ألغى الأوردر",
    "no_answer": "العميل لم يرد",
    "wrong_number": "رقم الهاتف غير صحيح",
    "call_back_later": "العميل طلب معاودة الاتصال لاحقاً",
    "address_verified": "تم التأكد من العنوان مع العميل",
}

_GOVERNORATES = [
    "القاهره", "الجيزه", "الاسكندريه", "القليوبيه", "الشرقيه", "الدقهليه", "الغربيه", "المنوفيه",
    "البحيره", "كفر الشيخ", "دمياط", "بورسعيد", "الاسماعيليه", "السويس", "الفيوم", "بني سويف",
    "المنيا", "اسيوط", "سوهاج", "قنا", "الاقصر", "اسوان", "البحر الاحمر", "مطروح", "شمال سيناء",
    "جنوب سيناء", "الوادي الجديد",
    # very common cities / districts people write instead of the governorate
    "شبين الكوم", "طنطا", "المنصوره", "الزقازيق", "بنها", "المحله", "دمنهور", "العاشر من رمضان",
    "6 اكتوبر", "السادس من اكتوبر", "الشيخ زايد", "التجمع", "مدينه نصر", "المعادي", "الهرم", "فيصل",
    "حلوان", "شبرا", "مصر الجديده", "الرحاب", "مدينتي", "العبور", "الشروق", "بدر", "القاهره الجديده",
    "cairo", "giza", "alexandria", "mansoura", "tanta",
]
_STREET_WORDS = [
    "شارع", "ش ", "طريق", "ميدان", "حي ", "منطقه", "عماره", "برج", "كمبوند", "عزبه", "قريه", "مركز",
    "كفر", "نجع", "حاره", "زقاق", "محور", "كورنيش", "street", "st.", "st ", "road", "rd ",
]
_LANDMARK_WORDS = ["بجوار", "بجانب", "امام", "خلف", "قدام", "ورا", "جنب", "مقابل", "تقاطع", "عند", "مدرسه", "مسجد", "جامع", "صيدليه", "محطه", "بنزينه"]
_PLACEHOLDER_ADDRESSES = {"", "غير محدد", "لا يوجد", "none", "null", "n/a", "-", "--"}
_DEFAULT_NAMES = {"", "عميلنا العزيز", "عميل", "customer", "client", "none", "null"}


@dataclass
class RiskAssessment:
    score: int
    level: str
    reasons: List[str] = field(default_factory=list)
    address_quality: int = 0

    @property
    def recommended_channel(self) -> str:
        return CHANNEL_MANUAL_CALL if self.level == LEVEL_HIGH else CHANNEL_WHATSAPP


def normalize_text(text: str) -> str:
    """Light Arabic normalization: unify alef/ya/ta-marbuta, drop diacritics & tatweel, Arabic-Indic digits -> ASCII."""
    t = str(text or "").lower()
    t = re.sub(r"[\u064B-\u0652\u0640]", "", t)
    t = re.sub(r"[أإآٱ]", "ا", t)
    t = t.replace("ى", "ي").replace("ة", "ه")
    t = t.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    return re.sub(r"\s+", " ", t).strip()


def is_valid_egyptian_mobile(phone: str) -> bool:
    """Accepts 01XXXXXXXXX, 201XXXXXXXXX, +201XXXXXXXXX (010/011/012/015 prefixes)."""
    digits = re.sub(r"\D", "", normalize_text(phone))
    if digits.startswith("0020"):
        digits = digits[4:]
    elif digits.startswith("20") and len(digits) == 12:
        digits = digits[2:]
    if len(digits) == 10 and digits.startswith("1"):  # country code / leading zero stripped
        digits = "0" + digits
    return bool(re.fullmatch(r"01[0125]\d{8}", digits))


def score_address_quality(address: Optional[str]) -> int:
    """Returns 0-100 (100 = very clear, deliverable address)."""
    norm = normalize_text(address or "")
    if norm in _PLACEHOLDER_ADDRESSES or len(norm) < 4:
        return 0
    quality = 0
    # 1) length / level of detail (up to 30)
    quality += min(30, int(len(norm) / 40 * 30))
    # 2) governorate or city mentioned (25)
    if any(g in norm for g in _GOVERNORATES):
        quality += 25
    # 3) street / area / building word (25)
    if any(w in norm for w in _STREET_WORDS):
        quality += 25
    # 4) building / apartment number or a landmark (20)
    if re.search(r"\d", norm) or any(w in norm for w in _LANDMARK_WORDS):
        quality += 20
    return min(100, quality)


class RiskEngine:
    """Stateless calculator: feed it an order's data + customer history, get a RiskAssessment."""

    def __init__(self, medium_threshold: int = 25, high_threshold: int = 50):
        self.medium_threshold = medium_threshold
        self.high_threshold = high_threshold

    def level_for(self, score: int) -> str:
        if score >= self.high_threshold:
            return LEVEL_HIGH
        if score >= self.medium_threshold:
            return LEVEL_MEDIUM
        return LEVEL_LOW

    def assess_new_order(
        self,
        customer_name: str,
        customer_phone: str,
        shipping_address: str,
        history: Optional[Dict[str, int]] = None,
    ) -> RiskAssessment:
        history = history or {}
        total = int(history.get("total_orders", 0))
        confirmed = int(history.get("confirmed", 0))
        cancelled = int(history.get("cancelled", 0))
        no_reply = int(history.get("no_reply", 0))

        score = 0
        reasons: List[str] = []

        # ---- customer history ----
        if total == 0:
            score += NEW_CUSTOMER_POINTS
            reasons.append(f"عميل جديد بدون سجل تعامل سابق (+{NEW_CUSTOMER_POINTS})")
        if cancelled:
            pts = min(CANCELLED_POINTS_CAP, cancelled * CANCELLED_POINTS_EACH)
            score += pts
            reasons.append(f"ألغى {cancelled} أوردر سابق (+{pts})")
        if no_reply:
            pts = min(NO_REPLY_POINTS_CAP, no_reply * NO_REPLY_POINTS_EACH)
            score += pts
            reasons.append(f"لم يرد على {no_reply} أوردر سابق (+{pts})")
        if confirmed:
            bonus = min(CONFIRMED_BONUS_CAP, confirmed * CONFIRMED_BONUS_EACH)
            score -= bonus
            reasons.append(f"أكد {confirmed} أوردر سابق بنجاح (-{bonus})")

        # ---- address & information quality ----
        quality = score_address_quality(shipping_address)
        addr_pts = round((100 - quality) / 100 * MAX_ADDRESS_RISK)
        score += addr_pts
        if quality < 40:
            reasons.append(f"العنوان غير واضح أو ناقص - جودة {quality}/100 (+{addr_pts})")
        elif quality < 75:
            reasons.append(f"العنوان متوسط الوضوح - جودة {quality}/100 (+{addr_pts})")
        else:
            reasons.append(f"العنوان واضح ومفصّل - جودة {quality}/100 (+{addr_pts})")

        if not is_valid_egyptian_mobile(customer_phone):
            score += INVALID_PHONE_POINTS
            reasons.append(f"رقم الموبايل غير مطابق لصيغة الأرقام المصرية (+{INVALID_PHONE_POINTS})")

        name_norm = normalize_text(customer_name)
        if name_norm in _DEFAULT_NAMES or len(name_norm.split()) < 2:
            score += WEAK_NAME_POINTS
            reasons.append(f"اسم العميل ناقص أو غير محدد (+{WEAK_NAME_POINTS})")

        score = max(0, min(100, score))
        return RiskAssessment(score=score, level=self.level_for(score), reasons=reasons, address_quality=quality)

    def apply_event(
        self,
        current_score: int,
        event: str,
        previous_reasons: Optional[List[str]] = None,
        extra_delta: int = 0,
        extra_reason: Optional[str] = None,
    ) -> RiskAssessment:
        """Shifts the current score by the event's delta and returns the refreshed assessment."""
        if event not in EVENT_DELTAS:
            raise ValueError(f"Unknown risk event '{event}'.")
        delta = EVENT_DELTAS[event] + extra_delta
        score = max(0, min(100, int(current_score) + delta))
        reasons = list(previous_reasons or [])
        sign = "+" if EVENT_DELTAS[event] >= 0 else ""
        reasons.append(f"{EVENT_LABELS_AR[event]} ({sign}{EVENT_DELTAS[event]})")
        if extra_reason:
            reasons.append(extra_reason)
        # keep the reason trail short enough for the dashboard
        reasons = reasons[-12:]
        return RiskAssessment(score=score, level=self.level_for(score), reasons=reasons)
