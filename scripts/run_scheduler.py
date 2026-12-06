"""
Periodic worker trigger for Docker / production deployments.

The Anti-Ghosting reminder (after ANTI_GHOSTING_HOURS) and the Fallback escalation to MANUAL_CALL
(after FALLBACK_MANUAL_CALL_HOURS, which also raises the order's risk score) only run when their
endpoints are called. This tiny loop calls them every SWEEP_INTERVAL_SECONDS (default 15 minutes)
using real time (simulate_hours=0).

Environment variables:
    SCHEDULER_BASE_URL      default http://cod-api:8000
    SWEEP_INTERVAL_SECONDS  default 900

Usage:
    python scripts/run_scheduler.py          # loop forever
    python scripts/run_scheduler.py --once   # run both sweeps once and exit
"""
import os
import sys
import time
import urllib.error
import urllib.request

BASE_URL = os.getenv("SCHEDULER_BASE_URL", "http://cod-api:8000").rstrip("/")
INTERVAL_SECONDS = float(os.getenv("SWEEP_INTERVAL_SECONDS", "900"))
JOBS = [
    "/api/v1/workers/run-anti-ghosting?simulate_hours=0",
    "/api/v1/workers/run-fallback-escalation?simulate_hours=0",
]


def call(path: str) -> bool:
    request = urllib.request.Request(f"{BASE_URL}{path}", data=b"", method="POST")
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            print(f"[scheduler] POST {path} -> {response.status}", flush=True)
            return 200 <= response.status < 300
    except (urllib.error.URLError, OSError) as exc:
        print(f"[scheduler] POST {path} failed: {exc}", flush=True)
        return False


def run_once() -> bool:
    results = [call(path) for path in JOBS]
    return all(results)


def main() -> int:
    if "--once" in sys.argv:
        return 0 if run_once() else 1
    print(f"[scheduler] started: every {INTERVAL_SECONDS:.0f}s against {BASE_URL}", flush=True)
    while True:
        run_once()
        time.sleep(INTERVAL_SECONDS)


if __name__ == "__main__":
    sys.exit(main())
