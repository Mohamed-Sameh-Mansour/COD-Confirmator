#!/usr/bin/env python3
"""
Helper script to initialize the OpenWA session, print the engine RAM profile,
and register the FastAPI `/api/whatsapp/incoming` webhook with HMAC signature & group filters.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import settings
from app.services.openwa.session_manager import OpenWASessionManager


def main():
    parser = argparse.ArgumentParser(description="Initialize OpenWA Session & Webhook")
    parser.add_argument(
        "--webhook-url",
        default="http://host.docker.internal:8000/api/whatsapp/incoming",
        help="Public or Docker-reachable URL for FastAPI /api/whatsapp/incoming",
    )
    args = parser.parse_args()

    mgr = OpenWASessionManager(settings)
    print("=== OpenWA Engine Profile ===")
    print(mgr.get_engine_profile_info())

    print("\n1. Creating / Starting OpenWA Session...")
    session_info = mgr.create_or_start_session()
    print("Session Response:", session_info)

    print("\n2. Registering Incoming Webhook with Anti-Group Filter & HMAC Secret...")
    wh_info = mgr.register_webhook(args.webhook_url, ignore_groups=True)
    print("Webhook Registration Response:", wh_info)


if __name__ == "__main__":
    main()
