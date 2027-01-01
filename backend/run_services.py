r"""Combined 24/7 cloud runner for GreenhouseGuard backend services.

Runs:
  1. backend/mqtt_bridge.py (RandomForest ML inference + safety guard)
  2. backend/telegram_bot.py (if TELEGRAM_BOT_TOKEN is set)
  3. Lightweight HTTP health server on $PORT (required by Render free Web Services)

Usage:
    python backend/run_services.py
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("greenhouse.runner")


class _HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"GreenhouseGuard Backend Services Running\n")

    def log_message(self, format: str, *args: object) -> None:
        return  # Keep logs clean


def start_health_server() -> None:
    port_str = os.getenv("PORT", "").strip()
    if not port_str:
        return
    port = int(port_str)
    server = ThreadingHTTPServer(("0.0.0.0", port), _HealthHandler)
    logger.info("Health check server listening on port %d", port)
    threading.Thread(target=server.serve_forever, daemon=True).start()


def run_supervised(name: str, script_rel: str) -> None:
    script_path = REPO_ROOT / script_rel
    while True:
        logger.info("Starting %s (%s)...", name, script_rel)
        proc = subprocess.Popen([sys.executable, str(script_path)], cwd=str(REPO_ROOT))
        code = proc.wait()
        logger.warning("%s exited with code %s; restarting in 5s...", name, code)
        time.sleep(5)


def main() -> None:
    start_health_server()

    threads: list[threading.Thread] = [
        threading.Thread(
            target=run_supervised,
            args=("mqtt_bridge", "backend/mqtt_bridge.py"),
            daemon=True,
        )
    ]

    if os.getenv("TELEGRAM_BOT_TOKEN", "").strip():
        threads.append(
            threading.Thread(
                target=run_supervised,
                args=("telegram_bot", "backend/telegram_bot.py"),
                daemon=True,
            )
        )
    else:
        logger.info("TELEGRAM_BOT_TOKEN not set; running mqtt_bridge only.")

    for t in threads:
        t.start()

    try:
        while True:
            time.sleep(60)
    except KeyboardInterrupt:
        logger.info("Shutting down runner...")


if __name__ == "__main__":
    main()
