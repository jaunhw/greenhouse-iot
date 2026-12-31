r"""Telegram Bot for GreenhouseGuard live status, alerts, and Gemini Q&A.

Subscribes to the same MQTT broker (via mqtt_config.json) as mqtt_bridge.py
and dashboard/app.py, and lets anyone check greenhouse status or ask questions
from Telegram.

Setup:
  1. Create a bot via @BotFather on Telegram and copy the Bot Token.
  2. Set environment variables (PowerShell):
       $env:TELEGRAM_BOT_TOKEN="123456:ABC-..."
       $env:GEMINI_API_KEY="AIza..."   # optional, for AI Q&A
  3. Run:
       .\.venv\Scripts\python.exe backend/telegram_bot.py

Commands in Telegram:
  /start, /help   Show menu
  /status         Show latest sensors, ML prediction, and actuator state
  /alert_on       Enable automatic stress/fallback notifications
  /alert_off      Disable automatic notifications
  <any message>   Ask Gemini AI about current greenhouse condition
"""

from __future__ import annotations

import json
import logging
import os
import ssl
import sys
import threading
import time
from pathlib import Path
from typing import Any

import paho.mqtt.client as mqtt
import requests

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.llm_assistant import ask_gemini_text, build_greenhouse_context
from backend.mqtt_config import load_mqtt_config

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("greenhouse.telegram_bot")

ALERT_LABELS = {
    "Heat_Stress",
    "Water_Stress",
    "Multiple_Stress",
    "Overwatered",
    "Soil_Out_Of_Pot",
    "SAFE_FALLBACK",
}
ALERT_COOLDOWN_SEC = 60.0


class GreenhouseState:
    """Thread-safe holder for latest MQTT telemetry and alert subscribers."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.mqtt_connected = False
        self.sensors: dict[str, Any] | None = None
        self.prediction: dict[str, Any] | None = None
        self.actuator: dict[str, Any] | None = None
        self.health: dict[str, Any] | None = None
        self.alert_chats: set[int] = set()
        self.last_alert_label: str | None = None
        self.last_alert_at: float = 0.0

    def format_status_message(self) -> str:
        with self.lock:
            sensors = dict(self.sensors) if self.sensors else None
            pred = dict(self.prediction) if self.prediction else None
            act = dict(self.actuator) if self.actuator else None
            connected = self.mqtt_connected

        lines = ["🌱 *GreenhouseGuard — Status Terkini*"]
        lines.append(f"• MQTT: `{'Connected' if connected else 'Disconnected'}`")

        if sensors:
            lines.append(
                f"• Suhu: *{sensors.get('temperature')} °C*\n"
                f"• Kelembapan Udara: *{sensors.get('humidity')} %*\n"
                f"• Kelembapan Tanah: *{sensors.get('soil_moisture')} ADC*\n"
                f"• Cahaya: *{sensors.get('light')} ADC*"
            )
        else:
            lines.append("• Sensor: _Menunggu data dari ESP32/simulator..._")

        if pred:
            conf = pred.get("confidence")
            conf_str = f" ({float(conf) * 100:.1f}%)" if conf is not None else ""
            lines.append(f"• Prediksi AI (RF): *{pred.get('prediction')}*{conf_str}")

        act_src = act or pred
        if act_src:
            lines.append(
                f"• Ventilasi Servo: `{act_src.get('ventilation', 'NORMAL')}`\n"
                f"• Pompa Air: `{act_src.get('pump', 'OFF')}`"
            )

        return "\n".join(lines)


def _create_mqtt_client(client_id: str) -> mqtt.Client:
    if hasattr(mqtt, "CallbackAPIVersion"):
        return mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=client_id,
        )
    return mqtt.Client(client_id=client_id)


def send_telegram_message(
    token: str, chat_id: int, text: str, parse_mode: str | None = "Markdown"
) -> None:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload: dict[str, Any] = {"chat_id": chat_id, "text": text}
    if parse_mode:
        payload["parse_mode"] = parse_mode
    try:
        resp = requests.post(url, json=payload, timeout=15)
        if not resp.ok and parse_mode:
            # Retry as plain text if Markdown formatting fails
            requests.post(url, json={"chat_id": chat_id, "text": text}, timeout=15)
    except requests.RequestException as exc:
        logger.warning("Failed to send Telegram message: %s", exc)


def start_mqtt_listener(state: GreenhouseState, token: str) -> mqtt.Client:
    cfg = load_mqtt_config()
    broker = str(cfg["broker"])
    port = int(cfg["port"])
    use_tls = bool(cfg.get("use_tls"))
    username = cfg.get("username") or None
    password = cfg.get("password") or None

    t_sensors = str(cfg["topic_sensors"])
    t_pred = str(cfg["topic_prediction"])
    t_act = str(cfg["topic_actuator"])
    t_health = str(cfg["topic_health"])

    client = _create_mqtt_client("greenhouseguard-telegram-bot")
    if username:
        client.username_pw_set(username, password)
    if use_tls:
        client.tls_set(cert_reqs=ssl.CERT_REQUIRED, tls_version=ssl.PROTOCOL_TLS_CLIENT)

    def on_connect(c, _u, _f, rc, _p=None):
        with state.lock:
            state.mqtt_connected = (rc == 0)
        if rc == 0:
            logger.info("Telegram bot connected to MQTT %s:%s", broker, port)
            c.subscribe([(t_sensors, 1), (t_pred, 1), (t_act, 1), (t_health, 1)])
        else:
            logger.error("MQTT connect failed rc=%s", rc)

    def on_disconnect(_c, _u, _f=None, rc=None, _p=None):
        with state.lock:
            state.mqtt_connected = False

    def on_message(_c, _u, msg):
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
        except Exception:
            return

        alert_targets: list[int] = []
        alert_text = ""
        now = time.monotonic()

        with state.lock:
            if msg.topic == t_sensors:
                state.sensors = payload
            elif msg.topic == t_pred:
                state.prediction = payload
            elif msg.topic == t_act:
                state.actuator = payload
            elif msg.topic == t_health:
                state.health = payload

            if msg.topic in (t_pred, t_act):
                label = str(payload.get("prediction", ""))
                if label in ALERT_LABELS and state.alert_chats:
                    changed = label != state.last_alert_label
                    cooled = (now - state.last_alert_at) >= ALERT_COOLDOWN_SEC
                    if changed or cooled:
                        state.last_alert_label = label
                        state.last_alert_at = now
                        alert_targets = list(state.alert_chats)
                        alert_text = (
                            f"⚠️ *Peringatan GreenhouseGuard: {label}*\n"
                            f"Ventilasi: `{payload.get('ventilation', '-')}` | "
                            f"Pompa: `{payload.get('pump', '-')}`\n"
                            "Ketik /status untuk detail lengkap."
                        )

        for chat_id in alert_targets:
            send_telegram_message(token, chat_id, alert_text)

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    client.connect_async(broker, port, keepalive=60)
    client.loop_start()
    return client


def handle_user_message(
    token: str, chat_id: int, text: str, state: GreenhouseState, gemini_key: str
) -> None:
    cmd = text.strip()
    lower = cmd.lower()

    if lower.startswith("/start") or lower.startswith("/help"):
        help_msg = (
            "🌱 *Selamat datang di Bot GreenhouseGuard!*\n\n"
            "Perintah yang tersedia:\n"
            "• /status — Cek suhu, kelembapan, tanah, cahaya, prediksi AI & aktuator\n"
            "• /alert_on — Aktifkan notifikasi otomatis saat tanaman stres\n"
            "• /alert_off — Matikan notifikasi otomatis\n"
            "• Ketik pertanyaan apa saja (mis. _\"Apakah suhu sekarang aman?\"_) "
            "untuk bertanya langsung ke Gemini AI."
        )
        send_telegram_message(token, chat_id, help_msg)
        return

    if lower.startswith("/status") or lower.startswith("/kondisi"):
        send_telegram_message(token, chat_id, state.format_status_message())
        return

    if lower.startswith("/alert_on"):
        with state.lock:
            state.alert_chats.add(chat_id)
        send_telegram_message(
            token,
            chat_id,
            "🔔 Notifikasi otomatis *AKTIF*. Kamu akan diberi tahu jika terdeteksi stres atau mode aman.",
        )
        return

    if lower.startswith("/alert_off"):
        with state.lock:
            state.alert_chats.discard(chat_id)
        send_telegram_message(token, chat_id, "🔕 Notifikasi otomatis *DIMATIKAN*.")
        return

    # Free-text question -> Gemini AI with live greenhouse context
    if not gemini_key:
        send_telegram_message(
            token,
            chat_id,
            "Gemini API Key belum diset di server bot. Gunakan /status untuk melihat data sensor.",
        )
        return

    with state.lock:
        ctx = build_greenhouse_context(
            sensors=state.sensors,
            prediction=state.prediction,
            actuator=state.actuator,
        )

    try:
        answer = ask_gemini_text(cmd, ctx, api_key=gemini_key)
        send_telegram_message(token, chat_id, answer, parse_mode=None)
    except Exception as exc:
        logger.warning("Gemini error: %s", exc)
        send_telegram_message(token, chat_id, f"Gagal menghubungi Gemini AI: {exc}", parse_mode=None)


def main() -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit(
            "TELEGRAM_BOT_TOKEN belum diset.\n"
            "Buat bot di @BotFather lalu jalankan di PowerShell:\n"
            '  $env:TELEGRAM_BOT_TOKEN="TOKEN_KAMU"\n'
            '  .\\.venv\\Scripts\\python.exe backend/telegram_bot.py'
        )

    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    state = GreenhouseState()
    mqtt_client = start_mqtt_listener(state, token)

    logger.info("GreenhouseGuard Telegram Bot is polling...")
    offset = 0
    base_url = f"https://api.telegram.org/bot{token}/getUpdates"

    try:
        while True:
            try:
                resp = requests.get(
                    base_url,
                    params={"timeout": 25, "offset": offset},
                    timeout=30,
                )
                data = resp.json()
                for update in data.get("result", []):
                    offset = update["update_id"] + 1
                    msg = update.get("message") or {}
                    chat = msg.get("chat") or {}
                    chat_id = chat.get("id")
                    text = msg.get("text")
                    if chat_id and text:
                        handle_user_message(token, int(chat_id), text, state, gemini_key)
            except requests.RequestException as exc:
                logger.warning("Telegram polling error: %s", exc)
                time.sleep(3)
    except KeyboardInterrupt:
        logger.info("Stopping Telegram bot...")
    finally:
        mqtt_client.loop_stop()
        mqtt_client.disconnect()


if __name__ == "__main__":
    main()
