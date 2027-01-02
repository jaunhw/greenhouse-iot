r"""Lumen Telegram Bot — Smart Greenhouse live status, alerts, and Gemini Q&A.

Features:
  - Warm, human-friendly Lumen chat UI with Interactive Inline Keyboard Buttons
  - Human-readable sensor values (Soil % & Light level) alongside raw data
  - Automatic stress/fallback push alerts (/alert_on, /alert_off)
  - Direct Gemini AI Q&A about live greenhouse conditions
  - Auto-registers bot commands & description on startup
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
logger = logging.getLogger("lumen.telegram_bot")

ALERT_LABELS = {
    "Heat_Stress",
    "Water_Stress",
    "Multiple_Stress",
    "Overwatered",
    "Soil_Out_Of_Pot",
    "SAFE_FALLBACK",
}
ALERT_COOLDOWN_SEC = 60.0

FRIENDLY_STATUS: dict[str, tuple[str, str]] = {
    "Optimal": ("🟢", "Kondisi Optimal — Semua parameter ideal"),
    "Heat_Stress": ("🟠", "Suhu Tinggi — Ventilasi dibuka otomatis"),
    "Water_Stress": ("🔵", "Tanah Kering — Irigasi diaktifkan"),
    "Low_Light": ("🟣", "Cahaya Rendah — Ruang cenderung gelap"),
    "Multiple_Stress": ("🔴", "Stres Ganda — Ventilasi & irigasi aktif"),
    "Overwatered": ("💧", "Kelebihan Air — Pompa dikunci aman"),
    "Soil_Out_Of_Pot": ("⚠️", "Probe Tanah Terlepas — Cek sensor tanah"),
    "SAFE_FALLBACK": ("🛡️", "Mode Aman — Pompa dimatikan otomatis"),
}


def main_menu_keyboard() -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [
                {"text": "📊 Cek Kondisi Sekarang", "callback_data": "cmd_status"},
                {"text": "💡 Saran Perawatan AI", "callback_data": "cmd_advice"},
            ],
            [
                {"text": "🔔 Aktifkan Alert", "callback_data": "cmd_alert_on"},
                {"text": "🔇 Matikan Alert", "callback_data": "cmd_alert_off"},
            ],
        ]
    }


def _soil_pct(adc: float) -> int:
    # 4095 = dry (0%), ~800 = wet (100%)
    pct = ((4095.0 - adc) / (4095.0 - 800.0)) * 100.0
    return int(max(0, min(100, round(pct))))


def _light_label(adc: float) -> str:
    pct = int(max(0, min(100, round(((4095.0 - adc) / 4095.0) * 100.0))))
    if pct >= 70:
        return f"Terang ({pct}%)"
    if pct >= 30:
        return f"Redup ({pct}%)"
    return f"Gelap ({pct}%)"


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

        conn_badge = "🟢 Online" if connected else "🔴 Offline"
        lines = [f"🌿 *Lumen Smart Greenhouse*  ({conn_badge})", "━━━━━━━━━━━━━━━━━━"]

        if pred:
            label = str(pred.get("prediction", "Optimal"))
            icon, desc = FRIENDLY_STATUS.get(label, ("🌱", label))
            conf = pred.get("confidence")
            conf_str = f" • Keyakinan `{float(conf) * 100:.0f}%`" if conf is not None else ""
            lines.append(f"{icon} *{desc}*{conf_str}\n")

        if sensors:
            t = float(sensors.get("temperature", 0))
            h = float(sensors.get("humidity", 0))
            s = float(sensors.get("soil_moisture", 0))
            l = float(sensors.get("light", 0))
            lines.append(
                f"🌡️ *Suhu Udara:* `{t:.1f} °C`\n"
                f"💧 *Kelembapan Udara:* `{h:.1f} %`\n"
                f"🪴 *Kelembapan Tanah:* `{_soil_pct(s)}%` _(ADC {int(s)})_\n"
                f"☀️ *Pencahayaan:* `{_light_label(l)}`"
            )
        else:
            lines.append("⏳ _Menunggu pembacaan sensor dari ESP32..._")

        act_src = act or pred
        if act_src:
            vent = "Terbuka (90°)" if act_src.get("ventilation") == "OPEN" else "Tertutup (0°)"
            pump = "Menyala 🚿" if act_src.get("pump") == "ON" else "Mati"
            lines.append(
                "\n⚙️ *Status Perangkat*\n"
                f"• Ventilasi Servo: `{vent}`\n"
                f"• Pompa Irigasi: `{pump}`"
            )

        lines.append("\n💬 _Ketik pertanyaan apa saja untuk bertanya langsung ke Lumen AI._")
        return "\n".join(lines)


def _create_mqtt_client(client_id: str) -> mqtt.Client:
    if hasattr(mqtt, "CallbackAPIVersion"):
        return mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=client_id,
        )
    return mqtt.Client(client_id=client_id)


def send_telegram_message(
    token: str,
    chat_id: int,
    text: str,
    parse_mode: str | None = "Markdown",
    reply_markup: dict[str, Any] | None = None,
) -> None:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload: dict[str, Any] = {"chat_id": chat_id, "text": text}
    if parse_mode:
        payload["parse_mode"] = parse_mode
    if reply_markup:
        payload["reply_markup"] = reply_markup
    try:
        resp = requests.post(url, json=payload, timeout=15)
        if not resp.ok and parse_mode:
            fallback = {"chat_id": chat_id, "text": text}
            if reply_markup:
                fallback["reply_markup"] = reply_markup
            requests.post(url, json=fallback, timeout=15)
    except requests.RequestException as exc:
        logger.warning("Failed to send Telegram message: %s", exc)


def answer_callback_query(token: str, callback_id: str) -> None:
    try:
        requests.post(
            f"https://api.telegram.org/bot{token}/answerCallbackQuery",
            json={"callback_query_id": callback_id},
            timeout=10,
        )
    except requests.RequestException:
        pass


def configure_bot_profile(token: str) -> None:
    """Register friendly Telegram commands & description on startup."""
    try:
        requests.post(
            f"https://api.telegram.org/bot{token}/setMyCommands",
            json={
                "commands": [
                    {"command": "start", "description": "Buka menu utama Lumen"},
                    {"command": "status", "description": "Cek suhu, tanah, cahaya & aktuator"},
                    {"command": "alert_on", "description": "Aktifkan notifikasi otomatis"},
                    {"command": "alert_off", "description": "Matikan notifikasi otomatis"},
                ]
            },
            timeout=10,
        )
        requests.post(
            f"https://api.telegram.org/bot{token}/setMyShortDescription",
            json={"short_description": "Lumen — Asisten & pemantau rumah kaca pintar berbasis IoT, Random Forest, dan Gemini AI."},
            timeout=10,
        )
    except requests.RequestException:
        pass


def start_mqtt_listener(state: GreenhouseState, token: str) -> mqtt.Client:
    configure_bot_profile(token)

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

    client = _create_mqtt_client("lumen-telegram-bot")
    if username:
        client.username_pw_set(username, password)
    if use_tls:
        client.tls_set(cert_reqs=ssl.CERT_REQUIRED, tls_version=ssl.PROTOCOL_TLS_CLIENT)

    def on_connect(c, _u, _f, rc, _p=None):
        with state.lock:
            state.mqtt_connected = (rc == 0)
        if rc == 0:
            logger.info("Lumen Telegram bot connected to MQTT %s:%s", broker, port)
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
                        icon, desc = FRIENDLY_STATUS.get(label, ("⚠️", label))
                        alert_targets = list(state.alert_chats)
                        alert_text = (
                            f"{icon} *Peringatan Lumen: {desc}*\n"
                            f"• Ventilasi: `{payload.get('ventilation', '-')}`\n"
                            f"• Pompa Air: `{payload.get('pump', '-')}`"
                        )

        for chat_id in alert_targets:
            send_telegram_message(token, chat_id, alert_text, reply_markup=main_menu_keyboard())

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

    if lower.startswith("/start") or lower.startswith("/help") or cmd == "cmd_start":
        help_msg = (
            "🌿 *Halo! Saya Lumen, asisten rumah kaca pintar Anda.*\n\n"
            "Pilih tombol di bawah untuk memantau kondisi tanaman, mengaktifkan peringatan otomatis, "
            "atau langsung ketik pertanyaan apa saja tentang tanaman Anda!"
        )
        send_telegram_message(token, chat_id, help_msg, reply_markup=main_menu_keyboard())
        return

    if lower.startswith("/status") or lower.startswith("/kondisi") or cmd == "cmd_status":
        send_telegram_message(
            token, chat_id, state.format_status_message(), reply_markup=main_menu_keyboard()
        )
        return

    if lower.startswith("/alert_on") or cmd == "cmd_alert_on":
        with state.lock:
            state.alert_chats.add(chat_id)
        send_telegram_message(
            token,
            chat_id,
            "🔔 *Notifikasi Otomatis Aktif*\nLumen akan langsung mengabari Anda jika tanaman mengalami stres panas, kekeringan, atau gangguan sistem.",
            reply_markup=main_menu_keyboard(),
        )
        return

    if lower.startswith("/alert_off") or cmd == "cmd_alert_off":
        with state.lock:
            state.alert_chats.discard(chat_id)
        send_telegram_message(
            token,
            chat_id,
            "🔕 *Notifikasi Otomatis Dimatikan*\nAnda tetap bisa mengecek kondisi kapan saja lewat tombol di bawah.",
            reply_markup=main_menu_keyboard(),
        )
        return

    if cmd == "cmd_advice":
        cmd = "Berikan ringkasan kondisi rumah kaca saat ini dan saran perawatan terbaik dalam 3 kalimat."

    if not gemini_key:
        send_telegram_message(
            token,
            chat_id,
            "GEMINI_API_KEY belum diset di server. Tekan *Cek Kondisi Sekarang* untuk melihat data sensor.",
            reply_markup=main_menu_keyboard(),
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
        send_telegram_message(
            token, chat_id, f"🌿 *Lumen AI:*\n\n{answer}", parse_mode=None, reply_markup=main_menu_keyboard()
        )
    except Exception as exc:
        logger.warning("Gemini error: %s", exc)
        send_telegram_message(token, chat_id, f"Gagal menghubungi Lumen AI: {exc}", parse_mode=None)


def process_telegram_update(
    token: str, update: dict[str, Any], state: GreenhouseState, gemini_key: str
) -> None:
    """Process either a text message or an inline button callback_query."""
    if "callback_query" in update:
        cb = update["callback_query"]
        cb_id = cb.get("id")
        data = cb.get("data", "")
        chat_id = (cb.get("message") or {}).get("chat", {}).get("id")
        if cb_id:
            answer_callback_query(token, cb_id)
        if chat_id and data:
            handle_user_message(token, int(chat_id), data, state, gemini_key)
        return

    msg = update.get("message") or {}
    chat_id = (msg.get("chat") or {}).get("id")
    text = msg.get("text")
    if chat_id and text:
        handle_user_message(token, int(chat_id), text, state, gemini_key)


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

    logger.info("Lumen Telegram Bot is polling...")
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
                    process_telegram_update(token, update, state, gemini_key)
            except requests.RequestException as exc:
                logger.warning("Telegram polling error: %s", exc)
                time.sleep(3)
    except KeyboardInterrupt:
        logger.info("Stopping Lumen Telegram bot...")
    finally:
        mqtt_client.loop_stop()
        mqtt_client.disconnect()


if __name__ == "__main__":
    main()
