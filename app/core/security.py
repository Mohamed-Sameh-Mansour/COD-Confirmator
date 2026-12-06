"""
Security, HMAC-SHA256 Webhook Verification, and Egyptian Phone Normalization Utilities.
Implements Choice 6C (HMAC-SHA256 for OpenWA, Shopify, WooCommerce + DEV_MODE toggle)
and Anti-Ban phone formatting for OpenWA (@c.us format).
"""
import base64
import hashlib
import hmac
import re
from typing import Optional
from app.core.exceptions import WebhookSignatureError, StorePayloadValidationError


def compute_hmac_sha256_hex(secret: str, payload: bytes) -> str:
    """Computes a hex-encoded HMAC-SHA256 signature (used by OpenWA webhooks)."""
    if not secret:
        raise ValueError("Secret key must not be empty.")
    return hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def compute_hmac_sha256_base64(secret: str, payload: bytes) -> str:
    """Computes a Base64-encoded HMAC-SHA256 signature (used by Shopify & WooCommerce webhooks)."""
    if not secret:
        raise ValueError("Secret key must not be empty.")
    digest = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).digest()
    return base64.b64encode(digest).decode("utf-8")


def verify_openwa_signature(payload: bytes, signature_header: Optional[str], secret: str, dev_mode_skip: bool = False) -> bool:
    """
    Verifies the HMAC-SHA256 signature sent by OpenWA Gateway.
    Accepts either raw hex or 'sha256=<hex>' format.
    """
    if dev_mode_skip and not signature_header:
        return True
    if not signature_header:
        raise WebhookSignatureError("Missing OpenWA webhook signature header.")
    clean_sig = signature_header.strip()
    if clean_sig.startswith("sha256="):
        clean_sig = clean_sig.split("=", 1)[1]
    expected = compute_hmac_sha256_hex(secret, payload)
    if not hmac.compare_digest(clean_sig.lower(), expected.lower()):
        raise WebhookSignatureError("Invalid OpenWA HMAC-SHA256 signature.")
    return True


def verify_store_signature(
    payload: bytes,
    signature_header: Optional[str],
    secret: str,
    platform: str = "shopify",
    dev_mode_skip: bool = False,
) -> bool:
    """
    Verifies Shopify/WooCommerce Base64 HMAC-SHA256 or Custom Token signatures.
    """
    if dev_mode_skip and not signature_header:
        return True
    if not signature_header:
        raise WebhookSignatureError(f"Missing signature header for platform '{platform}'.")

    platform_lower = platform.lower()
    if platform_lower in ("shopify", "woocommerce"):
        expected_b64 = compute_hmac_sha256_base64(secret, payload)
        expected_hex = compute_hmac_sha256_hex(secret, payload)
        sig = signature_header.strip()
        if hmac.compare_digest(sig, expected_b64) or hmac.compare_digest(sig.lower(), expected_hex.lower()):
            return True
        raise WebhookSignatureError(f"Invalid {platform} HMAC signature.")
    else:
        # Custom token comparison
        if hmac.compare_digest(signature_header.strip(), secret.strip()):
            return True
        raise WebhookSignatureError("Invalid custom store webhook token.")


def normalize_egyptian_phone(phone: str) -> str:
    """
    Normalizes Egyptian and international phone numbers into pure international digits (e.g., '201012345678').
    Handles:
      - '01012345678' -> '201012345678'
      - '+20 10 1234 5678' -> '201012345678'
      - '00201012345678' -> '201012345678'
      - '201012345678@c.us' -> '201012345678'
    """
    if not phone or not isinstance(phone, str):
        raise StorePayloadValidationError("Phone number is required and must be a valid string.")

    cleaned = phone.strip()
    if "@" in cleaned:
        cleaned = cleaned.split("@", 1)[0]

    # Strip all non-digit characters except leading +
    digits = re.sub(r"\D", "", cleaned)

    if digits.startswith("00"):
        digits = digits[2:]

    # Egyptian local format: 11 digits starting with 010, 011, 012, or 015
    if len(digits) == 11 and digits.startswith(("010", "011", "012", "015")):
        digits = "2" + digits
    # 10 digits starting with 10, 11, 12, 15 (missing leading zero)
    elif len(digits) == 10 and digits.startswith(("10", "11", "12", "15")):
        digits = "20" + digits

    if len(digits) < 10 or len(digits) > 15:
        raise StorePayloadValidationError(
            f"Invalid phone number length after normalization: '{digits}' (from '{phone}')."
        )
    return digits


def format_openwa_chat_id(phone: str) -> str:
    """
    Formats a phone number into OpenWA's required chatId format: '<international_digits>@c.us'.
    Rejects group IDs (@g.us) or unmapped privacy LIDs (@lid) when formatting customer outbound numbers.
    """
    if phone and phone.strip().endswith("@g.us"):
        raise StorePayloadValidationError("Direct customer confirmation cannot target a group chat (@g.us).")
    digits = normalize_egyptian_phone(phone)
    return f"{digits}@c.us"


def extract_phone_from_chat_id(chat_id: str) -> str:
    """Extracts normalized digits from an OpenWA chatId such as '201012345678@c.us'."""
    if not chat_id or not isinstance(chat_id, str):
        raise StorePayloadValidationError("Invalid OpenWA chatId.")
    if chat_id.endswith("@lid"):
        raise StorePayloadValidationError("Privacy @lid identifier cannot be directly treated as a phone number without LID mapping.")
    return normalize_egyptian_phone(chat_id)
