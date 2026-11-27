"""
Configuration Management Module for COD Confirmator V3.0 (OpenWA Edition).
Supports both Local Virtual Environment (.env / SQLite / Local Queue) and Production (Docker / PostgreSQL / Redis / Celery).
Compatible with both Pydantic v1 and Pydantic v2.
"""
import os
from typing import List, Optional
from dotenv import load_dotenv

load_dotenv()


class Settings:
    """Application-wide configuration settings loaded from environment variables with safe defaults."""

    def __init__(self, **overrides):
        # App General
        self.APP_NAME: str = overrides.get("APP_NAME", os.getenv("APP_NAME", "COD Confirmator V3.0 - SaaS Pipeline"))
        self.APP_VERSION: str = overrides.get("APP_VERSION", os.getenv("APP_VERSION", "3.0.0"))
        self.ENVIRONMENT: str = overrides.get("ENVIRONMENT", os.getenv("ENVIRONMENT", "development"))
        self.DEBUG: bool = str(overrides.get("DEBUG", os.getenv("DEBUG", "true"))).lower() in ("true", "1", "yes")
        self.SECRET_KEY: str = overrides.get("SECRET_KEY", os.getenv("SECRET_KEY", "super-secret-cod-key-change-in-production"))
        self.DEV_MODE_SKIP_SIGNATURE: bool = str(
            overrides.get("DEV_MODE_SKIP_SIGNATURE", os.getenv("DEV_MODE_SKIP_SIGNATURE", "true"))
        ).lower() in ("true", "1", "yes")

        # Database Configuration (Choice 2C: Dual Support SQLite for Local ENV + PostgreSQL for Production)
        self.DB_BACKEND: str = overrides.get("DB_BACKEND", os.getenv("DB_BACKEND", "sqlite")).lower()
        self.SQLITE_DB_PATH: str = overrides.get("SQLITE_DB_PATH", os.getenv("SQLITE_DB_PATH", "./cod_confirmator.db"))
        self.DATABASE_URL: str = overrides.get(
            "DATABASE_URL",
            os.getenv("DATABASE_URL", f"sqlite:///{self.SQLITE_DB_PATH}"),
        )

        # OpenWA Gateway Configuration (Choice 1C: Supports both whatsapp-web.js and baileys)
        self.OPENWA_BASE_URL: str = overrides.get("OPENWA_BASE_URL", os.getenv("OPENWA_BASE_URL", "http://localhost:2785")).rstrip("/")
        self.OPENWA_API_KEY: str = overrides.get("OPENWA_API_KEY", os.getenv("OPENWA_API_KEY", "your_openwa_admin_or_operator_api_key"))
        self.OPENWA_SESSION_ID: str = overrides.get("OPENWA_SESSION_ID", os.getenv("OPENWA_SESSION_ID", "cod-confirmator-session"))
        self.OPENWA_ENGINE_TYPE: str = overrides.get("OPENWA_ENGINE_TYPE", os.getenv("OPENWA_ENGINE_TYPE", "whatsapp-web.js"))
        self.OPENWA_WEBHOOK_SECRET: str = overrides.get("OPENWA_WEBHOOK_SECRET", os.getenv("OPENWA_WEBHOOK_SECRET", "openwa_hmac_secret_2026"))
        self.OPENWA_SEND_PACING_ENABLED: bool = str(
            overrides.get("OPENWA_SEND_PACING_ENABLED", os.getenv("OPENWA_SEND_PACING_ENABLED", "true"))
        ).lower() in ("true", "1", "yes")
        self.OPENWA_SIMULATE_TYPING: bool = str(
            overrides.get("OPENWA_SIMULATE_TYPING", os.getenv("OPENWA_SIMULATE_TYPING", "true"))
        ).lower() in ("true", "1", "yes")
        self.OPENWA_MOCK_MODE: bool = str(
            overrides.get("OPENWA_MOCK_MODE", os.getenv("OPENWA_MOCK_MODE", "false"))
        ).lower() in ("true", "1", "yes")

        # Store Webhook Secrets (Choice 6C: Shopify, WooCommerce, Custom JSON)
        self.SHOPIFY_WEBHOOK_SECRET: str = overrides.get("SHOPIFY_WEBHOOK_SECRET", os.getenv("SHOPIFY_WEBHOOK_SECRET", "shopify_secret_key"))
        self.WOOCOMMERCE_WEBHOOK_SECRET: str = overrides.get("WOOCOMMERCE_WEBHOOK_SECRET", os.getenv("WOOCOMMERCE_WEBHOOK_SECRET", "woocommerce_secret_key"))
        self.CUSTOM_WEBHOOK_TOKEN: str = overrides.get("CUSTOM_WEBHOOK_TOKEN", os.getenv("CUSTOM_WEBHOOK_TOKEN", "custom_store_token"))

        # AI & Audio Free-Tier Configuration (Choice 4C: Gemini 2.5 Flash + Groq Llama-3.3 Fallback + Groq Whisper-Large-V3)
        self.GEMINI_API_KEY: str = overrides.get("GEMINI_API_KEY", os.getenv("GEMINI_API_KEY", ""))
        self.GEMINI_MODEL: str = overrides.get("GEMINI_MODEL", os.getenv("GEMINI_MODEL", "gemini-2.5-flash"))
        self.GROQ_API_KEY: str = overrides.get("GROQ_API_KEY", os.getenv("GROQ_API_KEY", ""))
        self.GROQ_LLM_MODEL: str = overrides.get("GROQ_LLM_MODEL", os.getenv("GROQ_LLM_MODEL", "llama-3.3-70b-versatile"))
        self.GROQ_STT_MODEL: str = overrides.get("GROQ_STT_MODEL", os.getenv("GROQ_STT_MODEL", "whisper-large-v3"))
        self.DEFAULT_STORE_NAME: str = overrides.get("DEFAULT_STORE_NAME", os.getenv("DEFAULT_STORE_NAME", "متجرنا الإلكتروني"))

        # Queue & Anti-Ban Protocol Configuration (Choice 3C: Celery + Redis with Local Async Fallback)
        self.QUEUE_MODE: str = overrides.get("QUEUE_MODE", os.getenv("QUEUE_MODE", "auto")).lower()  # 'celery', 'local', or 'auto'
        self.REDIS_URL: str = overrides.get("REDIS_URL", os.getenv("REDIS_URL", "redis://localhost:6379/0"))
        self.THROTTLE_MIN_DELAY_SECONDS: int = int(overrides.get("THROTTLE_MIN_DELAY_SECONDS", os.getenv("THROTTLE_MIN_DELAY_SECONDS", "15")))
        self.THROTTLE_MAX_DELAY_SECONDS: int = int(overrides.get("THROTTLE_MAX_DELAY_SECONDS", os.getenv("THROTTLE_MAX_DELAY_SECONDS", "30")))
        self.HOURLY_WARMUP_MESSAGE_LIMIT: int = int(overrides.get("HOURLY_WARMUP_MESSAGE_LIMIT", os.getenv("HOURLY_WARMUP_MESSAGE_LIMIT", "20")))
        self.ANTI_GHOSTING_HOURS: float = float(overrides.get("ANTI_GHOSTING_HOURS", os.getenv("ANTI_GHOSTING_HOURS", "6.0")))
        self.FALLBACK_MANUAL_CALL_HOURS: float = float(overrides.get("FALLBACK_MANUAL_CALL_HOURS", os.getenv("FALLBACK_MANUAL_CALL_HOURS", "24.0")))

        # Risk Scoring Configuration (LOW -> WhatsApp, MEDIUM -> WhatsApp, HIGH -> Manual Call)
        self.RISK_MEDIUM_THRESHOLD: int = int(overrides.get("RISK_MEDIUM_THRESHOLD", os.getenv("RISK_MEDIUM_THRESHOLD", "25")))
        self.RISK_HIGH_THRESHOLD: int = int(overrides.get("RISK_HIGH_THRESHOLD", os.getenv("RISK_HIGH_THRESHOLD", "50")))

    def validate_config(self) -> List[str]:
        """Returns a list of configuration warnings or errors."""
        issues: List[str] = []
        if self.OPENWA_ENGINE_TYPE not in ("whatsapp-web.js", "baileys"):
            issues.append(f"Invalid OPENWA_ENGINE_TYPE '{self.OPENWA_ENGINE_TYPE}'. Must be 'whatsapp-web.js' or 'baileys'.")
        if self.THROTTLE_MIN_DELAY_SECONDS < 0 or self.THROTTLE_MAX_DELAY_SECONDS < self.THROTTLE_MIN_DELAY_SECONDS:
            issues.append("THROTTLE_MAX_DELAY_SECONDS must be >= THROTTLE_MIN_DELAY_SECONDS and >= 0.")
        if self.HOURLY_WARMUP_MESSAGE_LIMIT <= 0:
            issues.append("HOURLY_WARMUP_MESSAGE_LIMIT must be > 0.")
        if self.ANTI_GHOSTING_HOURS <= 0 or self.FALLBACK_MANUAL_CALL_HOURS <= self.ANTI_GHOSTING_HOURS:
            issues.append("FALLBACK_MANUAL_CALL_HOURS must be greater than ANTI_GHOSTING_HOURS.")
        if not (0 < self.RISK_MEDIUM_THRESHOLD < self.RISK_HIGH_THRESHOLD <= 100):
            issues.append("RISK_MEDIUM_THRESHOLD must be > 0 and < RISK_HIGH_THRESHOLD (<= 100).")
        return issues

    def is_production(self) -> bool:
        """Checks if the environment is set to production."""
        return self.ENVIRONMENT.lower() in ("production", "prod")


settings = Settings()
