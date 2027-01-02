"""Lumen — Smart Greenhouse Monitoring & AI Assistant Dashboard.

Features:
  - Role-based login:
      * User  : Warm, clean, mobile-first PWA experience with human-friendly
                metrics, plant comfort insights, and "Tanya Lumen" Voice AI.
      * Admin : Full Admin Board with Built-in Cloud Simulation, manual MQTT
                overrides, ML class probabilities, and CSV telemetry export.
  - Embedded 24/7 Random Forest MQTT Bridge & Telegram Bot (Streamlit Cloud ready).
  - Full PWA support (manifest.json, service worker, mobile icons).
"""

from __future__ import annotations

import html
import json
import os
import ssl
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import paho.mqtt.client as mqtt
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from backend.inference import ACTUATOR_RESPONSE_MAP, GreenhousePredictor
from backend.llm_assistant import (
    CROP_PROFILES,
    DEFAULT_GEMINI_MODEL,
    TEMPLATE_QUESTIONS,
    ask_gemini_audio,
    ask_gemini_text,
    build_greenhouse_context,
    play_audio_on_device,
    synthesize_speech_mp3,
)
from backend.mqtt_bridge import BridgeConfig, GreenhouseMQTTBridge
from backend.mqtt_config import load_mqtt_config
from backend.telegram_bot import (
    GreenhouseState as TelegramState,
    process_telegram_update as tg_process_update,
    start_mqtt_listener as tg_start_mqtt,
)

_MQTT_DEFAULTS = load_mqtt_config()

st.set_page_config(
    page_title="Lumen — Smart Greenhouse",
    page_icon="🌿",
    layout="wide",
    initial_sidebar_state="collapsed",
)


def _get_secret_or_env(key: str, default: str = "") -> str:
    env_val = os.getenv(key)
    if env_val is not None and env_val != "":
        return env_val
    try:
        if key in st.secrets:
            return str(st.secrets[key])
    except Exception:
        pass
    return default


DEFAULT_BROKER = _get_secret_or_env("MQTT_BROKER", str(_MQTT_DEFAULTS["broker"]))
DEFAULT_PORT = int(_get_secret_or_env("MQTT_PORT", str(_MQTT_DEFAULTS["port"])))
DEFAULT_USE_TLS = _get_secret_or_env("MQTT_USE_TLS", str(_MQTT_DEFAULTS["use_tls"])).lower() in {"1", "true", "yes"}
DEFAULT_USERNAME = _get_secret_or_env("MQTT_USERNAME", str(_MQTT_DEFAULTS.get("username") or ""))
DEFAULT_PASSWORD = _get_secret_or_env("MQTT_PASSWORD", str(_MQTT_DEFAULTS.get("password") or ""))

TOPIC_SENSORS = _get_secret_or_env("MQTT_TOPIC_SENSORS", str(_MQTT_DEFAULTS["topic_sensors"]))
TOPIC_PREDICTION = _get_secret_or_env("MQTT_TOPIC_PREDICTION", str(_MQTT_DEFAULTS["topic_prediction"]))
TOPIC_ACTUATOR = _get_secret_or_env("MQTT_TOPIC_ACTUATOR", str(_MQTT_DEFAULTS["topic_actuator"]))
TOPIC_HEALTH = _get_secret_or_env("MQTT_TOPIC_HEALTH", str(_MQTT_DEFAULTS["topic_health"]))

STALE_THRESHOLD_SEC = float(_get_secret_or_env("SENSOR_STALE_TIMEOUT_SEC", "15.0"))

AUTH_ACCOUNTS: dict[str, dict[str, str]] = {
    "admin": {
        "password": _get_secret_or_env("DASHBOARD_ADMIN_PASS", "admin123"),
        "role": "admin",
        "display_name": "Administrator",
    },
    "user": {
        "password": _get_secret_or_env("DASHBOARD_USER_PASS", "user123"),
        "role": "user",
        "display_name": "Pengguna",
    },
}

STATUS_THEME: dict[str, tuple[str, str, str, str, str]] = {
    # label: (bg_gradient, accent_hex, emoji, human_title, human_desc)
    "Optimal": (
        "linear-gradient(135deg, rgba(6, 78, 59, 0.92) 0%, rgba(16, 185, 129, 0.35) 100%)",
        "#34d399",
        "🌿",
        "Semua Baik & Seimbang",
        "Suhu, kelembapan, media tanam, dan cahaya berada di titik ideal untuk pertumbuhan.",
    ),
    "Heat_Stress": (
        "linear-gradient(135deg, rgba(124, 45, 18, 0.92) 0%, rgba(249, 115, 22, 0.35) 100%)",
        "#fb923c",
        "🌡️",
        "Udara Terlalu Panas",
        "Lumen membuka ventilasi otomatis untuk menurunkan suhu di dalam rumah kaca.",
    ),
    "Water_Stress": (
        "linear-gradient(135deg, rgba(30, 58, 138, 0.92) 0%, rgba(59, 130, 246, 0.35) 100%)",
        "#60a5fa",
        "💧",
        "Tanaman Membutuhkan Air",
        "Media tanam mulai mengering. Sistem irigasi menyiram secukupnya secara otomatis.",
    ),
    "Low_Light": (
        "linear-gradient(135deg, rgba(76, 29, 149, 0.92) 0%, rgba(139, 92, 246, 0.35) 100%)",
        "#a78bfa",
        "🌙",
        "Pencahayaan Kurang",
        "Intensitas cahaya saat ini rendah. Pertimbangkan pencahayaan tambahan bila diperlukan.",
    ),
    "Multiple_Stress": (
        "linear-gradient(135deg, rgba(127, 29, 29, 0.92) 0%, rgba(239, 68, 68, 0.35) 100%)",
        "#f87171",
        "🚨",
        "Perlu Perhatian Segera",
        "Terdeteksi kombinasi stres suhu & kelembapan tanah. Ventilasi dan irigasi aktif.",
    ),
    "Overwatered": (
        "linear-gradient(135deg, rgba(22, 78, 99, 0.92) 0%, rgba(6, 182, 212, 0.35) 100%)",
        "#22d3ee",
        "🌊",
        "Media Tanam Terlalu Basah",
        "Kelembapan tanah berlebih. Pompa dikunci mati otomatis untuk melindungi akar.",
    ),
    "Soil_Out_Of_Pot": (
        "linear-gradient(135deg, rgba(120, 53, 15, 0.92) 0%, rgba(245, 158, 11, 0.35) 100%)",
        "#fbbf24",
        "⚠️",
        "Periksa Sensor Tanah",
        "Sensor kelembapan tanah terdeteksi terlepas dari media atau sangat kering.",
    ),
    "SAFE_FALLBACK": (
        "linear-gradient(135deg, rgba(127, 29, 29, 0.92) 0%, rgba(153, 27, 27, 0.45) 100%)",
        "#f87171",
        "🛡️",
        "Mode Perlindungan Aktif",
        "Koneksi terhenti sementara. Pompa dimatikan otomatis demi keamanan tanaman.",
    ),
}


def inject_pwa_support() -> None:
    """Inject PWA manifest, mobile meta tags, and service worker registration."""
    components.html(
        """
        <script>
        (function() {
            const doc = window.parent.document;
            const head = doc.head;
            if (!head.querySelector('link[rel="manifest"]')) {
                const manifest = doc.createElement('link');
                manifest.rel = 'manifest';
                manifest.href = '/app/static/manifest.json';
                head.appendChild(manifest);
            }
            const metas = [
                ['theme-color', '#10b981'],
                ['apple-mobile-web-app-capable', 'yes'],
                ['apple-mobile-web-app-status-bar-style', 'black-translucent'],
                ['apple-mobile-web-app-title', 'Lumen'],
                ['mobile-web-app-capable', 'yes']
            ];
            metas.forEach(([name, content]) => {
                if (!head.querySelector(`meta[name="${name}"]`)) {
                    const m = doc.createElement('meta');
                    m.name = name;
                    m.content = content;
                    head.appendChild(m);
                }
            });
            if (!head.querySelector('link[rel="apple-touch-icon"]')) {
                const icon = doc.createElement('link');
                icon.rel = 'apple-touch-icon';
                icon.href = '/app/static/icon-192.png';
                head.appendChild(icon);
            }
            if ('serviceWorker' in window.parent.navigator) {
                window.parent.navigator.serviceWorker
                    .register('/app/static/sw.js', { scope: '/' })
                    .catch(() => {});
            }
        })();
        </script>
        """,
        height=0,
    )


def inject_custom_css() -> None:
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&family=DM+Sans:wght@400;500;700&display=swap');

        html, body, [class*="css"] {
            font-family: 'Plus Jakarta Sans', 'DM Sans', -apple-system, sans-serif;
        }
        .stApp {
            background:
                radial-gradient(900px 450px at 8% -5%, rgba(16, 185, 129, 0.14), transparent 60%),
                radial-gradient(700px 400px at 95% 5%, rgba(251, 191, 36, 0.07), transparent 55%),
                #090d16;
            color: #e2e8f0;
        }
        .block-container {
            padding-top: 1.2rem !important;
            padding-bottom: 3rem !important;
            max-width: 1180px;
        }
        #MainMenu, footer { visibility: hidden; }
        header[data-testid="stHeader"] { background: transparent; }

        section[data-testid="stSidebar"] {
            background: #0d1322;
            border-right: 1px solid rgba(148, 163, 184, 0.12);
        }

        /* Clean Segmented Tabs */
        .stTabs [data-baseweb="tab-list"] {
            gap: 6px;
            background: rgba(15, 23, 42, 0.8);
            padding: 5px;
            border-radius: 14px;
            border: 1px solid rgba(148, 163, 184, 0.14);
            margin-bottom: 16px;
        }
        .stTabs [data-baseweb="tab"] {
            border-radius: 10px;
            padding: 8px 18px;
            font-weight: 600;
            font-size: 0.9rem;
            color: #94a3b8;
        }
        .stTabs [aria-selected="true"] {
            background: linear-gradient(135deg, #10b981, #059669) !important;
            color: #ffffff !important;
        }

        /* Sleek Pill & Action Buttons */
        .stButton > button, .stFormSubmitButton > button, .stDownloadButton > button {
            border-radius: 12px !important;
            border: 1px solid rgba(148, 163, 184, 0.22) !important;
            background: rgba(30, 41, 59, 0.65) !important;
            color: #f1f5f9 !important;
            font-weight: 600 !important;
            font-size: 0.88rem !important;
            padding: 0.58rem 1rem !important;
            transition: all 0.2s cubic-bezier(0.4, 0, 0.2, 1) !important;
        }
        .stButton > button:hover, .stFormSubmitButton > button:hover, .stDownloadButton > button:hover {
            border-color: rgba(52, 211, 153, 0.7) !important;
            background: rgba(16, 185, 129, 0.22) !important;
            transform: translateY(-1px);
        }

        /* Top Minimal Nav */
        .lm-nav {
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 12px;
            padding: 14px 20px;
            background: rgba(15, 23, 42, 0.72);
            backdrop-filter: blur(16px);
            border: 1px solid rgba(148, 163, 184, 0.14);
            border-radius: 18px;
            margin-bottom: 16px;
        }
        .lm-brand {
            display: flex;
            align-items: center;
            gap: 12px;
        }
        .lm-logo {
            width: 40px;
            height: 40px;
            border-radius: 12px;
            background: radial-gradient(circle at 30% 30%, #fbbf24, #10b981);
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 1.25rem;
            box-shadow: 0 6px 18px rgba(16, 185, 129, 0.28);
        }
        .lm-brand-title {
            font-size: 1.25rem;
            font-weight: 800;
            letter-spacing: -0.02em;
            color: #ffffff;
            line-height: 1.1;
        }
        .lm-brand-sub {
            font-size: 0.78rem;
            color: #94a3b8;
            margin-top: 2px;
        }
        .lm-nav-right {
            display: flex;
            align-items: center;
            gap: 8px;
            flex-wrap: wrap;
        }
        .lm-badge {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            padding: 5px 12px;
            border-radius: 999px;
            font-size: 0.75rem;
            font-weight: 600;
            background: rgba(30, 41, 59, 0.85);
            border: 1px solid rgba(148, 163, 184, 0.2);
            color: #cbd5e1;
        }
        .lm-badge-live {
            background: rgba(16, 185, 129, 0.14);
            border-color: rgba(52, 211, 153, 0.35);
            color: #6ee7b7;
        }
        .lm-badge-off {
            background: rgba(239, 68, 68, 0.14);
            border-color: rgba(248, 113, 113, 0.35);
            color: #fca5a5;
        }
        @keyframes lmPulse {
            0%, 100% { opacity: 1; }
            50% { opacity: 0.35; }
        }
        .lm-dot {
            width: 7px;
            height: 7px;
            border-radius: 50%;
            display: inline-block;
        }
        .lm-dot-on { background: #34d399; animation: lmPulse 1.8s infinite; }
        .lm-dot-off { background: #f87171; }

        /* Hero Status Card */
        .lm-hero-card {
            border-radius: 22px;
            padding: 24px 26px;
            border: 1px solid rgba(255, 255, 255, 0.12);
            box-shadow: 0 18px 40px rgba(0, 0, 0, 0.32);
            margin-bottom: 18px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 18px;
        }
        .lm-hero-left {
            max-width: 680px;
        }
        .lm-hero-kicker {
            font-size: 0.76rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.08em;
            opacity: 0.9;
        }
        .lm-hero-title {
            font-size: 1.65rem;
            font-weight: 800;
            color: #ffffff;
            margin: 6px 0 6px 0;
            letter-spacing: -0.02em;
        }
        .lm-hero-desc {
            font-size: 0.94rem;
            color: rgba(255, 255, 255, 0.88);
            line-height: 1.45;
            margin: 0;
        }
        .lm-hero-right {
            background: rgba(9, 13, 22, 0.42);
            backdrop-filter: blur(10px);
            border: 1px solid rgba(255, 255, 255, 0.14);
            border-radius: 16px;
            padding: 14px 18px;
            min-width: 175px;
        }
        .lm-conf-num {
            font-size: 1.55rem;
            font-weight: 800;
            color: #ffffff;
            margin: 2px 0 8px 0;
        }
        .lm-track {
            width: 100%;
            height: 6px;
            background: rgba(255, 255, 255, 0.18);
            border-radius: 999px;
            overflow: hidden;
        }
        .lm-fill {
            height: 100%;
            border-radius: 999px;
            transition: width 0.45s ease;
        }

        /* 4-Col Environment Cards */
        .lm-env-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
            gap: 14px;
            margin-bottom: 14px;
        }
        .lm-env-card {
            background: rgba(15, 23, 42, 0.72);
            border: 1px solid rgba(148, 163, 184, 0.14);
            border-radius: 18px;
            padding: 18px 20px;
            transition: transform 0.2s ease, border-color 0.2s ease;
        }
        .lm-env-card:hover {
            transform: translateY(-2px);
            border-color: rgba(52, 211, 153, 0.4);
        }
        .lm-env-top {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 12px;
        }
        .lm-env-name {
            font-size: 0.82rem;
            font-weight: 600;
            color: #94a3b8;
        }
        .lm-env-tag {
            font-size: 0.72rem;
            font-weight: 700;
            padding: 3px 9px;
            border-radius: 999px;
            background: rgba(255, 255, 255, 0.07);
            color: #e2e8f0;
        }
        .lm-env-val {
            font-size: 1.75rem;
            font-weight: 800;
            color: #f8fafc;
            letter-spacing: -0.02em;
            margin-bottom: 10px;
        }
        .lm-env-foot {
            font-size: 0.76rem;
            color: #64748b;
            margin-top: 8px;
        }

        /* 2-Col Device Strip */
        .lm-dev-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
            gap: 14px;
            margin-bottom: 22px;
        }
        .lm-dev-card {
            background: rgba(15, 23, 42, 0.6);
            border: 1px solid rgba(148, 163, 184, 0.14);
            border-radius: 16px;
            padding: 16px 20px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 12px;
        }
        .lm-dev-title {
            font-size: 0.94rem;
            font-weight: 700;
            color: #f1f5f9;
        }
        .lm-dev-sub {
            font-size: 0.78rem;
            color: #64748b;
            margin-top: 2px;
        }
        .lm-dev-pill-on {
            padding: 6px 14px;
            border-radius: 999px;
            font-size: 0.78rem;
            font-weight: 700;
            background: rgba(16, 185, 129, 0.2);
            color: #34d399;
            border: 1px solid rgba(52, 211, 153, 0.4);
        }
        .lm-dev-pill-off {
            padding: 6px 14px;
            border-radius: 999px;
            font-size: 0.78rem;
            font-weight: 700;
            background: rgba(148, 163, 184, 0.12);
            color: #94a3b8;
            border: 1px solid rgba(148, 163, 184, 0.2);
        }

        /* Login Card */
        .lm-login-hero {
            background: linear-gradient(145deg, rgba(15, 23, 42, 0.95) 0%, rgba(6, 78, 59, 0.78) 100%);
            border: 1px solid rgba(52, 211, 153, 0.24);
            border-radius: 24px;
            padding: 36px 28px 30px 28px;
            text-align: center;
            margin-top: 1.5rem;
            margin-bottom: 18px;
            box-shadow: 0 24px 50px rgba(0, 0, 0, 0.42);
        }
        .lm-login-emblem {
            width: 64px;
            height: 64px;
            margin: 0 auto 14px auto;
            border-radius: 18px;
            background: radial-gradient(circle at 30% 30%, #fbbf24, #10b981);
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 2rem;
            box-shadow: 0 12px 26px rgba(16, 185, 129, 0.35);
        }
        .lm-login-hero h1 {
            margin: 0;
            font-size: 2rem;
            font-weight: 800;
            letter-spacing: -0.03em;
            color: #ffffff;
        }
        .lm-login-hero p {
            margin: 8px 0 0 0;
            color: #cbd5e1;
            font-size: 0.95rem;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _create_mqtt_client(client_id: str) -> mqtt.Client:
    if hasattr(mqtt, "CallbackAPIVersion"):
        return mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=client_id,
        )
    return mqtt.Client(client_id=client_id)


@dataclass
class TelemetryState:
    """Thread-safe shared store updated by the MQTT background thread."""

    lock: threading.Lock = field(default_factory=threading.Lock)
    mqtt_connected: bool = False
    mqtt_error: str | None = None
    last_message_monotonic: float | None = None
    last_message_utc: str | None = None

    latest_sensors: dict[str, Any] | None = None
    latest_prediction: dict[str, Any] | None = None
    latest_actuator: dict[str, Any] | None = None
    bridge_health: dict[str, Any] | None = None
    history: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=300))


class DashboardMQTTWorker:
    """Manages a persistent background paho-mqtt subscription & override loop."""

    def __init__(
        self,
        broker: str,
        port: int,
        use_tls: bool,
        username: str,
        password: str,
        topics: tuple[str, str, str, str],
    ) -> None:
        self.broker = broker
        self.port = port
        self.use_tls = use_tls
        self.username = username
        self.password = password
        self.topics = topics
        self.state = TelemetryState()

        client_id = f"lumen-dashboard-{int(time.time() * 1000) % 100000}"
        self.client = _create_mqtt_client(client_id)
        if username:
            self.client.username_pw_set(username, password or None)
        if use_tls:
            self.client.tls_set(cert_reqs=ssl.CERT_REQUIRED)

        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message

        try:
            self.client.connect_async(self.broker, self.port, keepalive=60)
            self.client.loop_start()
        except Exception as exc:  # noqa: BLE001
            with self.state.lock:
                self.state.mqtt_connected = False
                self.state.mqtt_error = str(exc)

    def _on_connect(
        self,
        client: mqtt.Client,
        userdata: Any,
        flags: Any,
        reason_code: Any,
        properties: Any = None,
    ) -> None:
        ok = str(reason_code) in {"0", "Success"}
        with self.state.lock:
            self.state.mqtt_connected = ok
            self.state.mqtt_error = None if ok else f"Connection failed: {reason_code}"
        if ok:
            for topic in self.topics:
                client.subscribe(topic, qos=1)

    def _on_disconnect(self, client: mqtt.Client, userdata: Any, *args: Any) -> None:
        with self.state.lock:
            self.state.mqtt_connected = False

    def _on_message(
        self, client: mqtt.Client, userdata: Any, msg: mqtt.MQTTMessage
    ) -> None:
        try:
            payload = json.loads(msg.payload.decode("utf-8", errors="replace"))
        except json.JSONDecodeError:
            return
        if not isinstance(payload, dict):
            return

        now_mono = time.monotonic()
        now_iso = _utc_now().isoformat()
        topic = msg.topic
        topic_sensors, topic_pred, topic_act, topic_health = self.topics

        with self.state.lock:
            self.state.last_message_monotonic = now_mono
            self.state.last_message_utc = now_iso

            if topic == topic_sensors:
                self.state.latest_sensors = {**payload, "received_at": now_iso}
                if all(k in payload for k in ("temperature", "humidity", "soil_moisture", "light")):
                    self.state.history.append(
                        {
                            "timestamp": payload.get("timestamp") or now_iso,
                            "temperature": float(payload["temperature"]),
                            "humidity": float(payload["humidity"]),
                            "soil_moisture": float(payload["soil_moisture"]),
                            "light": float(payload["light"]),
                            "prediction": (
                                self.state.latest_prediction.get("prediction")
                                if self.state.latest_prediction
                                else None
                            ),
                        }
                    )

            elif topic == topic_pred:
                self.state.latest_prediction = payload
                sensors = payload.get("sensors")
                if isinstance(sensors, dict) and all(
                    k in sensors for k in ("temperature", "humidity", "soil_moisture", "light")
                ):
                    self.state.latest_sensors = {
                        **sensors,
                        "device_id": payload.get("device_id"),
                        "received_at": payload.get("received_at") or now_iso,
                    }
                    if self.state.history and self.state.history[-1].get("prediction") is None:
                        self.state.history[-1]["prediction"] = payload.get("prediction")
                    else:
                        self.state.history.append(
                            {
                                "timestamp": payload.get("received_at") or payload.get("timestamp") or now_iso,
                                "temperature": float(sensors["temperature"]),
                                "humidity": float(sensors["humidity"]),
                                "soil_moisture": float(sensors["soil_moisture"]),
                                "light": float(sensors["light"]),
                                "prediction": payload.get("prediction"),
                            }
                        )

            elif topic == topic_act:
                self.state.latest_actuator = payload

            elif topic == topic_health:
                self.state.bridge_health = payload

    def publish_actuator_override(
        self, ventilation: str, pump: str, reason: str = "admin_manual_override"
    ) -> bool:
        topic_act = self.topics[2]
        payload = {
            "prediction": "Optimal",
            "ventilation": ventilation,
            "pump": pump,
            "safety_override": True,
            "reason": reason,
            "timestamp": _utc_now().isoformat(),
        }
        info = self.client.publish(topic_act, json.dumps(payload), qos=1)
        return info.rc == mqtt.MQTT_ERR_SUCCESS

    def inject_simulation(self, scenario: str) -> dict[str, Any]:
        import random

        presets: dict[str, dict[str, float]] = {
            "Optimal": {"temperature": 42.2, "humidity": 34.0, "soil_moisture": 1147, "light": 0},
            "Heat_Stress": {"temperature": 48.1, "humidity": 20.1, "soil_moisture": 1401, "light": 0},
            "Water_Stress": {"temperature": 41.9, "humidity": 37.7, "soil_moisture": 2400, "light": 0},
            "Low_Light": {"temperature": 30.1, "humidity": 97.9, "soil_moisture": 1494, "light": 4054},
            "Multiple_Stress": {"temperature": 30.3, "humidity": 99.5, "soil_moisture": 2609, "light": 4095},
            "Overwatered": {"temperature": 42.1, "humidity": 34.3, "soil_moisture": 906, "light": 0},
            "Soil_Out_Of_Pot": {"temperature": 40.0, "humidity": 50.0, "soil_moisture": 3616, "light": 1365},
        }
        base = presets.get(scenario, presets["Optimal"])
        sensors = {
            "device_id": "lumen-cloud-simulator",
            "temperature": round(base["temperature"] + random.uniform(-0.2, 0.2), 2),
            "humidity": round(min(100.0, max(0.0, base["humidity"] + random.uniform(-0.4, 0.4))), 2),
            "soil_moisture": int(max(0, min(4095, base["soil_moisture"] + random.randint(-10, 10)))),
            "light": int(max(0, min(4095, base["light"]))),
        }

        ml_result: dict[str, Any] | None = None
        try:
            predictor = _get_cached_predictor()
            if predictor is not None:
                ml_result = predictor.predict(sensors)
        except Exception:
            ml_result = None

        if ml_result is None:
            act_map = ACTUATOR_RESPONSE_MAP.get(scenario, ACTUATOR_RESPONSE_MAP["Optimal"])
            ml_result = {
                "prediction": scenario,
                "confidence": 0.95,
                "probabilities": {scenario: 0.95},
                "ventilation": act_map["ventilation"],
                "pump": act_map["pump"],
                "dashboard_status": act_map["dashboard_status"],
                "model_version": "sim",
            }

        now_iso = _utc_now().isoformat()
        now_mono = time.monotonic()
        pred_payload = {**ml_result, "sensors": sensors, "sensor_valid": True, "received_at": now_iso}
        act_payload = {
            "prediction": ml_result["prediction"],
            "ventilation": ml_result["ventilation"],
            "pump": ml_result["pump"],
            "safety_override": False,
            "reason": "built_in_simulation",
            "timestamp": now_iso,
        }

        with self.state.lock:
            self.state.last_message_monotonic = now_mono
            self.state.last_message_utc = now_iso
            self.state.latest_sensors = {**sensors, "received_at": now_iso}
            self.state.latest_prediction = pred_payload
            self.state.latest_actuator = act_payload
            self.state.history.append(
                {
                    "timestamp": now_iso,
                    "temperature": float(sensors["temperature"]),
                    "humidity": float(sensors["humidity"]),
                    "soil_moisture": float(sensors["soil_moisture"]),
                    "light": float(sensors["light"]),
                    "prediction": ml_result["prediction"],
                }
            )

        if self.state.mqtt_connected:
            self.client.publish(self.topics[0], json.dumps(sensors), qos=1)
        return ml_result

    def snapshot(self) -> dict[str, Any]:
        with self.state.lock:
            age_sec = (
                None
                if self.state.last_message_monotonic is None
                else round(time.monotonic() - self.state.last_message_monotonic, 1)
            )
            return {
                "mqtt_connected": self.state.mqtt_connected,
                "mqtt_error": self.state.mqtt_error,
                "last_message_utc": self.state.last_message_utc,
                "message_age_sec": age_sec,
                "latest_sensors": dict(self.state.latest_sensors) if self.state.latest_sensors else None,
                "latest_prediction": dict(self.state.latest_prediction) if self.state.latest_prediction else None,
                "latest_actuator": dict(self.state.latest_actuator) if self.state.latest_actuator else None,
                "bridge_health": dict(self.state.bridge_health) if self.state.bridge_health else None,
                "history": list(self.state.history),
            }

    def close(self) -> None:
        try:
            self.client.loop_stop()
            self.client.disconnect()
        except Exception:  # noqa: BLE001
            pass


@st.cache_resource
def _get_cached_predictor() -> GreenhousePredictor | None:
    try:
        return GreenhousePredictor()
    except Exception:
        return None


@st.cache_resource
def start_embedded_backend_services() -> dict[str, str]:
    """Start Random Forest MQTT bridge & optional Telegram bot once per server process."""
    status = {"bridge": "disabled", "telegram": "disabled"}
    enabled = _get_secret_or_env("ENABLE_EMBEDDED_SERVICES", "true").lower() in {"1", "true", "yes"}
    if not enabled:
        return status

    cfg = BridgeConfig(
        broker=DEFAULT_BROKER,
        port=DEFAULT_PORT,
        username=DEFAULT_USERNAME or None,
        password=DEFAULT_PASSWORD or None,
        use_tls=DEFAULT_USE_TLS,
        client_id=f"lumen-cloud-bridge-{int(time.time()) % 10000}",
        topic_sensors=TOPIC_SENSORS,
        topic_prediction=TOPIC_PREDICTION,
        topic_actuator=TOPIC_ACTUATOR,
        topic_health=TOPIC_HEALTH,
    )

    def _bridge_worker() -> None:
        while True:
            try:
                bridge = GreenhouseMQTTBridge(config=cfg)
                bridge.run()
            except Exception:
                time.sleep(5)

    threading.Thread(target=_bridge_worker, daemon=True, name="embedded-rf-bridge").start()
    status["bridge"] = "running"

    tg_token = _get_secret_or_env("TELEGRAM_BOT_TOKEN", "").strip()
    gemini_key = _get_secret_or_env("GEMINI_API_KEY", "").strip()
    if tg_token:
        import requests as _requests

        def _telegram_worker() -> None:
            tg_state = TelegramState()
            tg_start_mqtt(tg_state, tg_token)
            offset = 0
            base_url = f"https://api.telegram.org/bot{tg_token}/getUpdates"
            while True:
                try:
                    resp = _requests.get(base_url, params={"timeout": 25, "offset": offset}, timeout=30)
                    data = resp.json()
                    for update in data.get("result", []):
                        offset = update["update_id"] + 1
                        tg_process_update(tg_token, update, tg_state, gemini_key)
                except Exception:
                    time.sleep(5)

        threading.Thread(target=_telegram_worker, daemon=True, name="embedded-telegram-bot").start()
        status["telegram"] = "running"

    return status


@st.cache_resource
def get_mqtt_worker(
    broker: str,
    port: int,
    use_tls: bool,
    username: str,
    password: str,
    topics: tuple[str, str, str, str],
) -> DashboardMQTTWorker:
    return DashboardMQTTWorker(
        broker=broker, port=port, use_tls=use_tls, username=username, password=password, topics=topics
    )


def render_login_screen() -> None:
    _, center, _ = st.columns([1, 1.35, 1])
    with center:
        st.markdown(
            """
            <div class="lm-login-hero">
                <div class="lm-login-emblem">🌿</div>
                <h1>Lumen</h1>
                <p>Smart Greenhouse Companion — Pantau tanaman, kendalikan iklim, dan bicara langsung dengan AI.</p>
            </div>
            """,
            unsafe_allow_html=True,
        )

        with st.form("login_form"):
            username = st.text_input("Username", placeholder="Masukkan username (user / admin)")
            password = st.text_input("Password", type="password", placeholder="Masukkan password")
            submit = st.form_submit_button("Masuk ke Lumen", use_container_width=True)

        if submit:
            account = AUTH_ACCOUNTS.get(username.strip().lower())
            if account and password == account["password"]:
                st.session_state["auth_role"] = account["role"]
                st.session_state["auth_name"] = account["display_name"]
                st.rerun()
            else:
                st.error("Username atau password tidak sesuai.")

        with st.expander("Akun Demo (User & Admin)", expanded=False):
            st.markdown(
                "- **User (Tampilan Nyaman & AI):** `user` / `user123`\n"
                "- **Admin (Admin Board & Simulator):** `admin` / `admin123`"
            )


def render_sidebar(
    role: str, display_name: str
) -> tuple[str, int, bool, str, str, tuple[str, str, str, str], int, str, bool, bool, str]:
    st.sidebar.markdown(f"### 🌿 Lumen\nAkun: **{display_name}** (`{role.upper()}`)")
    if st.sidebar.button("Keluar (Logout)", use_container_width=True):
        for k in ("auth_role", "auth_name"):
            st.session_state.pop(k, None)
        st.rerun()

    st.sidebar.divider()
    crop_name = st.sidebar.selectbox(
        "🌱 Profil Tanaman",
        options=list(CROP_PROFILES.keys()),
        index=0,
    )
    crop_info = CROP_PROFILES[crop_name]
    st.sidebar.caption(f"Target ideal: {crop_info['temp']} • RH {crop_info['humidity']}")

    enable_tts = st.sidebar.checkbox("🔊 Bacakan Jawaban AI (TTS)", value=True)
    refresh_sec = st.sidebar.slider("Refresh Otomatis (detik)", min_value=1, max_value=10, value=2)

    play_local_speaker = False
    broker = DEFAULT_BROKER
    port = DEFAULT_PORT
    use_tls = DEFAULT_USE_TLS
    username = DEFAULT_USERNAME
    password = DEFAULT_PASSWORD
    t_sensors, t_pred, t_act, t_health = TOPIC_SENSORS, TOPIC_PREDICTION, TOPIC_ACTUATOR, TOPIC_HEALTH
    gemini_api_key = _get_secret_or_env("GEMINI_API_KEY", "")

    if role == "admin":
        st.sidebar.divider()
        st.sidebar.subheader("Pengaturan Admin")
        gemini_api_key = st.sidebar.text_input("Gemini API Key", value=gemini_api_key, type="password")
        play_local_speaker = st.sidebar.checkbox("Putar di Speaker Lokal (MAX98357A)", value=False)
        broker = st.sidebar.text_input("MQTT Broker", value=DEFAULT_BROKER)
        port = int(st.sidebar.number_input("Port", min_value=1, max_value=65535, value=DEFAULT_PORT))
        use_tls = st.sidebar.checkbox("Gunakan TLS", value=DEFAULT_USE_TLS)
        username = st.sidebar.text_input("MQTT Username", value=DEFAULT_USERNAME)
        password = st.sidebar.text_input("MQTT Password", value=DEFAULT_PASSWORD, type="password")
        if st.sidebar.button("Reconnect MQTT", use_container_width=True):
            st.cache_resource.clear()
            st.rerun()

    return (
        broker,
        port,
        use_tls,
        username,
        password,
        (t_sensors, t_pred, t_act, t_health),
        refresh_sec,
        gemini_api_key,
        enable_tts,
        play_local_speaker,
        crop_name,
    )


def render_top_nav(role: str, display_name: str, crop_name: str, snap: dict[str, Any]) -> None:
    mqtt_ok = snap["mqtt_connected"]
    conn_cls = "lm-badge-live" if mqtt_ok else "lm-badge-off"
    dot_cls = "lm-dot-on" if mqtt_ok else "lm-dot-off"
    conn_txt = "Terhubung" if mqtt_ok else "Terputus"

    st.markdown(
        f"""
        <div class="lm-nav">
            <div class="lm-brand">
                <div class="lm-logo">🌿</div>
                <div>
                    <div class="lm-brand-title">Lumen</div>
                    <div class="lm-brand-sub">Smart Greenhouse Companion</div>
                </div>
            </div>
            <div class="lm-nav-right">
                <span class="lm-badge">🌱 {html.escape(crop_name)}</span>
                <span class="lm-badge">{html.escape(display_name)}</span>
                <span class="lm-badge {conn_cls}"><span class="lm-dot {dot_cls}"></span>{conn_txt}</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_live_overview(snap: dict[str, Any], crop_name: str) -> None:
    sensors = snap["latest_sensors"]
    pred = snap["latest_prediction"]
    actuator = snap["latest_actuator"]
    act_source = actuator or pred

    if pred:
        label = str(pred.get("prediction", "Optimal"))
        conf = pred.get("confidence")
        conf_pct = round(float(conf) * 100, 1) if conf is not None else 0.0
        conf_txt = f"{conf_pct:.0f}%" if conf is not None else "—"
        bg, accent, emoji, title, desc = STATUS_THEME.get(
            label,
            ("linear-gradient(135deg, #1e293b, #334155)", "#94a3b8", "🌿", label, "Status rumah kaca terkini."),
        )
        st.markdown(
            f"""
            <div class="lm-hero-card" style="background: {bg};">
                <div class="lm-hero-left">
                    <div class="lm-hero-kicker" style="color: {accent};">{emoji} Status Rumah Kaca • {html.escape(crop_name)}</div>
                    <div class="lm-hero-title">{html.escape(title)}</div>
                    <p class="lm-hero-desc">{html.escape(desc)}</p>
                </div>
                <div class="lm-hero-right">
                    <div class="lm-hero-kicker" style="color: #cbd5e1;">Keyakinan AI</div>
                    <div class="lm-conf-num">{conf_txt}</div>
                    <div class="lm-track">
                        <div class="lm-fill" style="width:{min(100.0, max(0.0, conf_pct))}%; background:{accent};"></div>
                    </div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    else:
        st.info("Menunggu data sensor pertama dari ESP32 atau mode simulasi di Admin Board...")

    if sensors:
        t_val = float(sensors["temperature"])
        h_val = float(sensors["humidity"])
        s_adc = int(round(float(sensors["soil_moisture"])))
        l_adc = int(round(float(sensors["light"])))

        soil_pct = int(max(0, min(100, round(((4095.0 - s_adc) / (4095.0 - 800.0)) * 100.0))))
        light_pct = int(max(0, min(100, round(((4095.0 - l_adc) / 4095.0) * 100.0))))

        t_tag = "Panas" if t_val >= 35 else ("Sejuk" if t_val <= 22 else "Nyaman")
        h_tag = "Lembap" if h_val >= 75 else ("Kering" if h_val <= 35 else "Ideal")
        s_tag = "Basah" if soil_pct >= 75 else ("Kering" if soil_pct <= 35 else "Ideal")
        l_tag = "Terang" if light_pct >= 70 else ("Redup" if light_pct >= 30 else "Gelap")

        t_str, h_str, s_str, l_str = f"{t_val:.1f} °C", f"{h_val:.0f}%", f"{soil_pct}%", f"{light_pct}%"
        t_bar = min(100.0, max(0.0, (t_val / 55.0) * 100.0))
        h_bar, s_bar, l_bar = min(100.0, max(0.0, h_val)), float(soil_pct), float(light_pct)
        s_foot = f"Bacaan sensor: {s_adc} ADC"
        l_foot = f"Bacaan sensor: {l_adc} ADC"
    else:
        t_str = h_str = s_str = l_str = "—"
        t_tag = h_tag = s_tag = l_tag = "Menunggu"
        t_bar = h_bar = s_bar = l_bar = 0.0
        s_foot = l_foot = "Belum ada pembacaan"

    st.markdown(
        f"""
        <div class="lm-env-grid">
            <div class="lm-env-card">
                <div class="lm-env-top">
                    <span class="lm-env-name">🌡️ Suhu Udara</span>
                    <span class="lm-env-tag">{t_tag}</span>
                </div>
                <div class="lm-env-val">{t_str}</div>
                <div class="lm-track"><div class="lm-fill" style="width:{t_bar:.0f}%; background:#fb923c;"></div></div>
                <div class="lm-env-foot">Sensor DHT11/DHT22</div>
            </div>
            <div class="lm-env-card">
                <div class="lm-env-top">
                    <span class="lm-env-name">💧 Kelembapan Udara</span>
                    <span class="lm-env-tag">{h_tag}</span>
                </div>
                <div class="lm-env-val">{h_str}</div>
                <div class="lm-track"><div class="lm-fill" style="width:{h_bar:.0f}%; background:#60a5fa;"></div></div>
                <div class="lm-env-foot">Relative Humidity</div>
            </div>
            <div class="lm-env-card">
                <div class="lm-env-top">
                    <span class="lm-env-name">🪴 Kelembapan Tanah</span>
                    <span class="lm-env-tag">{s_tag}</span>
                </div>
                <div class="lm-env-val">{s_str}</div>
                <div class="lm-track"><div class="lm-fill" style="width:{s_bar:.0f}%; background:#34d399;"></div></div>
                <div class="lm-env-foot">{s_foot}</div>
            </div>
            <div class="lm-env-card">
                <div class="lm-env-top">
                    <span class="lm-env-name">☀️ Pencahayaan</span>
                    <span class="lm-env-tag">{l_tag}</span>
                </div>
                <div class="lm-env-val">{l_str}</div>
                <div class="lm-track"><div class="lm-fill" style="width:{l_bar:.0f}%; background:#fbbf24;"></div></div>
                <div class="lm-env-foot">{l_foot}</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    vent = str((act_source or {}).get("ventilation", "NORMAL"))
    pump = str((act_source or {}).get("pump", "OFF"))
    vent_open = vent == "OPEN"
    pump_on = pump == "ON"

    st.markdown(
        f"""
        <div class="lm-dev-grid">
            <div class="lm-dev-card">
                <div>
                    <div class="lm-dev-title">🪟 Ventilasi &amp; Sirkulasi Udara</div>
                    <div class="lm-dev-sub">Servo 360° &amp; Kipas Pendingin</div>
                </div>
                <span class="{'lm-dev-pill-on' if vent_open else 'lm-dev-pill-off'}">
                    {'Terbuka (90°)' if vent_open else 'Tertutup (Normal)'}
                </span>
            </div>
            <div class="lm-dev-card">
                <div>
                    <div class="lm-dev-title">🚿 Sistem Irigasi Otomatis</div>
                    <div class="lm-dev-sub">Pompa 12V • Batas Aman 10 dtk</div>
                </div>
                <span class="{'lm-dev-pill-on' if pump_on else 'lm-dev-pill-off'}">
                    {'Sedang Menyiram' if pump_on else 'Siaga (Mati)'}
                </span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    history = snap["history"]
    if history:
        hist_df = pd.DataFrame(history)
        hist_df["timestamp"] = pd.to_datetime(hist_df["timestamp"], errors="coerce")
        hist_df = hist_df.dropna(subset=["timestamp"]).sort_values("timestamp")
        chart_df = hist_df.set_index("timestamp")

        c1, c2 = st.columns(2)
        with c1:
            st.markdown("**Riwayat Suhu & Kelembapan Udara**")
            st.area_chart(chart_df[["temperature", "humidity"]], height=220)
        with c2:
            st.markdown("**Riwayat Kelembapan Tanah & Cahaya (ADC)**")
            st.line_chart(chart_df[["soil_moisture", "light"]], height=220)


def render_admin_board(worker: DashboardMQTTWorker, svc_status: dict[str, str]) -> None:
    snap = worker.snapshot()
    pred = snap["latest_prediction"]
    actuator = snap["latest_actuator"]
    health = snap["bridge_health"]
    age_sec = snap["message_age_sec"]

    st.subheader("🛠️ Admin Board & Kontrol Teknis")

    h1, h2, h3, h4 = st.columns(4)
    h1.metric("MQTT Broker", "Online" if snap["mqtt_connected"] else "Offline")
    bridge_status = (health or {}).get("status", svc_status.get("bridge", "unknown"))
    model_ver = (health or {}).get("model_version") or (pred or {}).get("model_version") or "-"
    h2.metric("RandomForest Bridge", str(bridge_status).upper(), delta=f"v{model_ver}")
    h3.metric("Telegram Bot", svc_status.get("telegram", "disabled").upper())
    h4.metric("Data Terakhir", "Menunggu..." if age_sec is None else f"{age_sec:.1f} dtk lalu")

    if snap["mqtt_error"]:
        st.error(f"MQTT Error: {snap['mqtt_error']}")

    st.markdown("**🧪 Built-in Simulation Mode (Demo Tanpa Hardware):**")
    sim_col1, sim_col2 = st.columns([2, 1])
    with sim_col1:
        sim_scenario = st.selectbox(
            "Pilih Skenario Lingkungan",
            options=["Optimal", "Heat_Stress", "Water_Stress", "Low_Light", "Multiple_Stress", "Overwatered", "Soil_Out_Of_Pot"],
            key="admin_sim_scenario",
        )
    with sim_col2:
        st.write("")
        st.write("")
        if st.button("🚀 Jalankan Simulasi", use_container_width=True):
            res = worker.inject_simulation(sim_scenario)
            st.toast(f"Simulasi {res['prediction']} aktif!", icon="🧪")

    st.markdown("**🎛️ Kontrol Manual Aktuator (MQTT Override ke ESP32):**")
    o1, o2, o3, o4 = st.columns(4)
    if o1.button("🔓 Buka Ventilasi", use_container_width=True):
        worker.publish_actuator_override("OPEN", (actuator or pred or {}).get("pump", "OFF"))
        st.toast("Perintah OPEN dikirim!", icon="🪟")
    if o2.button("🔒 Tutup Ventilasi", use_container_width=True):
        worker.publish_actuator_override("NORMAL", (actuator or pred or {}).get("pump", "OFF"))
        st.toast("Perintah NORMAL dikirim!", icon="🪟")
    if o3.button("💧 Nyalakan Pompa", use_container_width=True):
        worker.publish_actuator_override((actuator or pred or {}).get("ventilation", "NORMAL"), "ON")
        st.toast("Perintah Pompa ON dikirim!", icon="🚿")
    if o4.button("🛑 Matikan Pompa", use_container_width=True):
        worker.publish_actuator_override((actuator or pred or {}).get("ventilation", "NORMAL"), "OFF")
        st.toast("Perintah Pompa OFF dikirim!", icon="🛑")

    col_prob, col_log = st.columns([1, 1.4])
    with col_prob:
        st.markdown("**Probabilitas Kelas RandomForest:**")
        probs = (pred or {}).get("probabilities")
        if isinstance(probs, dict) and probs:
            prob_df = pd.DataFrame({"Class": list(probs.keys()), "Probability": list(probs.values())}).sort_values("Probability", ascending=False).set_index("Class")
            st.bar_chart(prob_df)
        else:
            st.caption("Belum ada data probabilitas.")

    with col_log:
        st.markdown("**Log Telemetry & Ekspor CSV:**")
        history = snap["history"]
        if history:
            hist_df = pd.DataFrame(history).sort_values("timestamp", ascending=False)
            st.dataframe(hist_df.head(20), use_container_width=True, hide_index=True)
            st.download_button(
                "⬇️ Download Log (.csv)",
                data=hist_df.to_csv(index=False).encode("utf-8"),
                file_name="lumen_telemetry_log.csv",
                mime="text/csv",
                use_container_width=True,
            )
        else:
            st.caption("Belum ada data log.")


def render_ai_assistant(
    worker: DashboardMQTTWorker,
    gemini_api_key: str,
    enable_tts: bool,
    play_local_speaker: bool,
    crop_name: str,
) -> None:
    st.divider()
    st.subheader("💬 Tanya Lumen — Asisten Agronomi AI")
    st.caption(f"Ditenagai Gemini (`{DEFAULT_GEMINI_MODEL}`) • Disesuaikan untuk **{crop_name}**")

    if "ai_chat_history" not in st.session_state:
        st.session_state["ai_chat_history"] = []

    snap = worker.snapshot()
    context = build_greenhouse_context(
        sensors=snap["latest_sensors"],
        prediction=snap["latest_prediction"],
        actuator=snap["latest_actuator"],
        history=snap["history"],
        crop_name=crop_name,
    )

    selected_question: str | None = None
    btn_cols = st.columns(2)
    for idx, (btn_label, full_q) in enumerate(TEMPLATE_QUESTIONS):
        with btn_cols[idx % 2]:
            if st.button(btn_label, key=f"tpl_q_{idx}", use_container_width=True):
                selected_question = full_q

    recorded_audio = st.audio_input("🎤 Bicara langsung ke Lumen (Direct Audio)", key="voice_prompt")

    with st.form("custom_ai_form", clear_on_submit=True):
        custom_q = st.text_input("Ketik pertanyaan Anda:", placeholder=f"Contoh: Bagaimana kondisi {crop_name} sekarang?")
        submitted = st.form_submit_button("Tanya Lumen", use_container_width=True)
        if submitted and custom_q.strip():
            selected_question = custom_q.strip()

    if selected_question:
        with st.spinner("Lumen sedang menganalisis kondisi..."):
            try:
                answer = ask_gemini_text(selected_question, context, api_key=gemini_api_key)
                audio_bytes_out = synthesize_speech_mp3(answer) if (enable_tts and answer) else None
                if audio_bytes_out and play_local_speaker:
                    ok, msg = play_audio_on_device(audio_bytes_out)
                    st.toast(msg, icon="🔊" if ok else "ℹ️")
                st.session_state["ai_chat_history"].append(
                    {"question": selected_question, "answer": answer, "audio": audio_bytes_out}
                )
            except Exception as exc:  # noqa: BLE001
                st.error(f"Gagal menghubungi Lumen AI: {exc}")

    elif recorded_audio is not None:
        audio_bytes = recorded_audio.getvalue()
        audio_sig = hash(audio_bytes)
        if st.session_state.get("last_audio_sig") != audio_sig and audio_bytes:
            st.session_state["last_audio_sig"] = audio_sig
            with st.spinner("Lumen sedang mendengarkan..."):
                try:
                    mime_type = getattr(recorded_audio, "type", None) or "audio/wav"
                    answer = ask_gemini_audio(audio_bytes, mime_type, context, api_key=gemini_api_key)
                    audio_bytes_out = synthesize_speech_mp3(answer) if (enable_tts and answer) else None
                    if audio_bytes_out and play_local_speaker:
                        ok, msg = play_audio_on_device(audio_bytes_out)
                        st.toast(msg, icon="🔊" if ok else "ℹ️")
                    st.session_state["ai_chat_history"].append(
                        {"question": "🎤 Pertanyaan Suara", "answer": answer, "audio": audio_bytes_out}
                    )
                except Exception as exc:  # noqa: BLE001
                    st.error(f"Gagal memproses suara: {exc}")

    history_list = st.session_state["ai_chat_history"]
    if history_list:
        h_left, h_right = st.columns([3, 1])
        h_left.markdown(f"**Percakapan ({len(history_list)}):**")
        if h_right.button("🗑️ Bersihkan", use_container_width=True):
            st.session_state["ai_chat_history"] = []
            st.rerun()

        for idx, turn in enumerate(history_list):
            is_latest = idx == len(history_list) - 1
            with st.chat_message("user"):
                st.write(turn["question"])
            with st.chat_message("assistant", avatar="🌿"):
                st.write(turn["answer"])
                if turn.get("audio"):
                    st.audio(turn["audio"], format="audio/mp3", autoplay=is_latest)


def render_pwa_banner(enable_tts: bool) -> None:
    audio_txt = "🔊 Suara Aktif" if enable_tts else "🔇 Suara Mute"
    with st.expander(f"📲 Pasang Lumen di Layar Utama HP (PWA)  •  {audio_txt}", expanded=False):
        st.markdown(
            "- **Android (Chrome):** Ketuk menu **⋮** → **Add to Home screen / Install app**.\n"
            "- **iPhone (Safari):** Ketuk **Share** → **Add to Home Screen**."
        )


def main() -> None:
    inject_pwa_support()
    inject_custom_css()
    svc_status = start_embedded_backend_services()

    role = st.session_state.get("auth_role")
    display_name = st.session_state.get("auth_name", "Pengguna")
    if role not in {"admin", "user"}:
        render_login_screen()
        return

    (
        broker,
        port,
        use_tls,
        username,
        password,
        topics,
        refresh_sec,
        gemini_api_key,
        enable_tts,
        play_local_speaker,
        crop_name,
    ) = render_sidebar(role, display_name)

    worker = get_mqtt_worker(broker, port, use_tls, username, password, topics)

    if role == "admin":
        tab_monitor, tab_admin = st.tabs(["🌿 Beranda Lumen", "🛠️ Admin Board"])
        with tab_monitor:
            @st.fragment(run_every=refresh_sec)
            def _live_admin_monitor() -> None:
                snap = worker.snapshot()
                render_top_nav(role, display_name, crop_name, snap)
                render_live_overview(snap, crop_name)

            _live_admin_monitor()
            render_ai_assistant(worker, gemini_api_key, enable_tts, play_local_speaker, crop_name)
            render_pwa_banner(enable_tts)

        with tab_admin:
            render_admin_board(worker, svc_status)
    else:
        @st.fragment(run_every=refresh_sec)
        def _live_user_monitor() -> None:
            snap = worker.snapshot()
            render_top_nav(role, display_name, crop_name, snap)
            render_live_overview(snap, crop_name)

        _live_user_monitor()
        render_ai_assistant(worker, gemini_api_key, enable_tts, play_local_speaker, crop_name)
        render_pwa_banner(enable_tts)


if __name__ == "__main__":
    main()
