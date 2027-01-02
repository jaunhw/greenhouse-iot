"""Streamlit live monitoring dashboard for GreenhouseGuard.

Features:
  - Role-based login system:
      * User  : Clean, mobile-friendly UX focused on plant status, sensors,
                trends, and Gemini AI Voice & Chat Assistant.
      * Admin : Full Admin Board with manual MQTT actuator overrides, MQTT/API
                configuration, system diagnostics, class probabilities, and CSV export.
  - Custom HTML/CSS cards, status pills, and responsive layout.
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
from backend.inference import ACTUATOR_RESPONSE_MAP, GreenhousePredictor
from backend.mqtt_bridge import BridgeConfig, GreenhouseMQTTBridge
from backend.mqtt_config import load_mqtt_config
from backend.telegram_bot import (
    GreenhouseState as TelegramState,
    handle_user_message as tg_handle_message,
    start_mqtt_listener as tg_start_mqtt,
)

_MQTT_DEFAULTS = load_mqtt_config()

st.set_page_config(
    page_title="GreenhouseGuard — Smart Monitor",
    page_icon="🌱",
    layout="wide",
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

# Demo / configurable role credentials (override via env vars or st.secrets)
AUTH_ACCOUNTS: dict[str, dict[str, str]] = {
    "admin": {
        "password": _get_secret_or_env("DASHBOARD_ADMIN_PASS", "admin123"),
        "role": "admin",
        "display_name": "Administrator",
    },
    "user": {
        "password": _get_secret_or_env("DASHBOARD_USER_PASS", "user123"),
        "role": "user",
        "display_name": "Petani / User",
    },
}

STATUS_THEME: dict[str, tuple[str, str, str, str]] = {
    # label: (bg_gradient, badge_bg, friendly_title, friendly_desc)
    "Optimal": (
        "linear-gradient(135deg, #064e3b 0%, #047857 100%)",
        "#10b981",
        "Kondisi Tanaman Optimal",
        "Suhu, kelembapan, tanah, dan cahaya berada dalam rentang ideal.",
    ),
    "Heat_Stress": (
        "linear-gradient(135deg, #7c2d12 0%, #c2410c 100%)",
        "#f97316",
        "Peringatan Stres Panas",
        "Suhu udara tinggi terdeteksi. Ventilasi dibuka untuk menurunkan panas.",
    ),
    "Water_Stress": (
        "linear-gradient(135deg, #1e3a8a 0%, #1d4ed8 100%)",
        "#3b82f6",
        "Peringatan Kekurangan Air",
        "Media tanam kering. Sistem irigasi diaktifkan sesuai batas aman.",
    ),
    "Low_Light": (
        "linear-gradient(135deg, #4c1d95 0%, #6d28d9 100%)",
        "#8b5cf6",
        "Peringatan Cahaya Rendah",
        "Intensitas cahaya ruang rumah kaca rendah / gelap.",
    ),
    "Multiple_Stress": (
        "linear-gradient(135deg, #7f1d1d 0%, #b91c1c 100%)",
        "#ef4444",
        "Peringatan Stres Ganda",
        "Terdeteksi kombinasi stres lingkungan. Ventilasi & irigasi aktif.",
    ),
    "Overwatered": (
        "linear-gradient(135deg, #164e63 0%, #0e7490 100%)",
        "#06b6d4",
        "Peringatan Kelebihan Air",
        "Kelembapan tanah sangat tinggi. Pompa dikunci mati untuk mencegah busuk akar.",
    ),
    "Soil_Out_Of_Pot": (
        "linear-gradient(135deg, #78350f 0%, #b45309 100%)",
        "#f59e0b",
        "Sensor Tanah di Luar Pot",
        "Probe kelembapan tanah terdeteksi kering ekstrem / terlepas dari media.",
    ),
    "SAFE_FALLBACK": (
        "linear-gradient(135deg, #7f1d1d 0%, #991b1b 100%)",
        "#ef4444",
        "Mode Aman (Safe Fallback)",
        "Koneksi atau data sensor terganggu. Pompa otomatis dimatikan demi keamanan.",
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
                ['apple-mobile-web-app-title', 'GreenhouseGuard'],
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
        @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&family=JetBrains+Mono:wght@500;700&display=swap');

        html, body, [class*="css"] {
            font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif;
        }
        .stApp {
            background: radial-gradient(circle at 12% 8%, rgba(16, 185, 129, 0.12) 0%, transparent 38%),
                        radial-gradient(circle at 88% 12%, rgba(59, 130, 246, 0.10) 0%, transparent 36%),
                        #0b1120;
            color: #f1f5f9;
        }
        .block-container {
            padding-top: 1.4rem !important;
            padding-bottom: 2.5rem !important;
            max-width: 1280px;
        }
        #MainMenu, footer { visibility: hidden; }
        header[data-testid="stHeader"] {
            background: transparent;
        }

        /* Sidebar polish */
        section[data-testid="stSidebar"] {
            background: #0f172a;
            border-right: 1px solid rgba(148, 163, 184, 0.14);
        }

        /* Tabs */
        .stTabs [data-baseweb="tab-list"] {
            gap: 8px;
            background: rgba(15, 23, 42, 0.75);
            padding: 6px;
            border-radius: 14px;
            border: 1px solid rgba(148, 163, 184, 0.16);
        }
        .stTabs [data-baseweb="tab"] {
            border-radius: 10px;
            padding: 8px 18px;
            font-weight: 600;
            color: #94a3b8;
        }
        .stTabs [aria-selected="true"] {
            background: linear-gradient(135deg, #10b981, #059669) !important;
            color: #ffffff !important;
        }

        /* Buttons */
        .stButton > button, .stFormSubmitButton > button, .stDownloadButton > button {
            border-radius: 12px !important;
            border: 1px solid rgba(16, 185, 129, 0.35) !important;
            background: linear-gradient(180deg, rgba(30, 41, 59, 0.95), rgba(15, 23, 42, 0.98)) !important;
            color: #f8fafc !important;
            font-weight: 600 !important;
            padding: 0.55rem 1rem !important;
            transition: all 0.2s ease !important;
            box-shadow: 0 4px 12px rgba(0, 0, 0, 0.22) !important;
        }
        .stButton > button:hover, .stFormSubmitButton > button:hover, .stDownloadButton > button:hover {
            border-color: #34d399 !important;
            background: linear-gradient(135deg, #059669, #047857) !important;
            transform: translateY(-1px);
            box-shadow: 0 8px 20px rgba(16, 185, 129, 0.25) !important;
        }

        /* Hero Top Bar */
        .gg-hero {
            background: linear-gradient(135deg, rgba(15, 23, 42, 0.92) 0%, rgba(6, 78, 59, 0.88) 100%);
            backdrop-filter: blur(14px);
            border: 1px solid rgba(52, 211, 153, 0.24);
            border-radius: 20px;
            padding: 20px 26px;
            color: #f8fafc;
            margin-bottom: 18px;
            box-shadow: 0 16px 36px rgba(0, 0, 0, 0.32);
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 14px;
        }
        .gg-brand {
            display: flex;
            align-items: center;
            gap: 14px;
        }
        .gg-brand-icon {
            width: 48px;
            height: 48px;
            border-radius: 14px;
            background: linear-gradient(135deg, #10b981, #059669);
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 1.5rem;
            box-shadow: 0 8px 18px rgba(16, 185, 129, 0.35);
        }
        .gg-hero h1 {
            margin: 0;
            font-size: 1.55rem;
            font-weight: 800;
            letter-spacing: -0.025em;
            color: #ffffff;
        }
        .gg-hero p {
            margin: 3px 0 0 0;
            font-size: 0.88rem;
            color: #cbd5e1;
        }
        .gg-pills {
            display: flex;
            align-items: center;
            gap: 8px;
            flex-wrap: wrap;
        }
        .gg-pill {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            padding: 6px 13px;
            border-radius: 999px;
            font-size: 0.76rem;
            font-weight: 700;
            letter-spacing: 0.04em;
            text-transform: uppercase;
        }
        .gg-pill-admin { background: rgba(245, 158, 11, 0.2); color: #fcd34d; border: 1px solid rgba(245, 158, 11, 0.45); }
        .gg-pill-user { background: rgba(16, 185, 129, 0.2); color: #6ee7b7; border: 1px solid rgba(16, 185, 129, 0.45); }
        .gg-pill-ok { background: rgba(34, 197, 94, 0.18); color: #86efac; border: 1px solid rgba(34, 197, 94, 0.45); }
        .gg-pill-bad { background: rgba(239, 68, 68, 0.2); color: #fca5a5; border: 1px solid rgba(239, 68, 68, 0.45); }

        @keyframes ggPulse {
            0%, 100% { opacity: 1; transform: scale(1); }
            50% { opacity: 0.45; transform: scale(0.82); }
        }
        .gg-dot {
            width: 8px;
            height: 8px;
            border-radius: 50%;
            display: inline-block;
        }
        .gg-dot-live { background: #22c55e; animation: ggPulse 1.6s infinite; }
        .gg-dot-off { background: #ef4444; }

        /* Status Banner */
        .gg-status-banner {
            border-radius: 18px;
            padding: 22px 26px;
            color: #ffffff;
            margin-bottom: 18px;
            border: 1px solid rgba(255, 255, 255, 0.16);
            box-shadow: 0 14px 30px rgba(0, 0, 0, 0.28);
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 16px;
        }
        .gg-status-banner h2 {
            margin: 8px 0 4px 0;
            font-size: 1.45rem;
            font-weight: 800;
            color: #ffffff;
        }
        .gg-status-banner p {
            margin: 0;
            font-size: 0.94rem;
            color: rgba(255, 255, 255, 0.9);
        }
        .gg-conf-box {
            min-width: 170px;
            background: rgba(15, 23, 42, 0.32);
            border: 1px solid rgba(255, 255, 255, 0.18);
            border-radius: 14px;
            padding: 12px 16px;
        }
        .gg-conf-label {
            font-size: 0.72rem;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            opacity: 0.85;
            font-weight: 700;
        }
        .gg-conf-val {
            font-family: 'JetBrains Mono', monospace;
            font-size: 1.4rem;
            font-weight: 700;
            margin: 2px 0 6px 0;
        }
        .gg-bar-track {
            width: 100%;
            height: 7px;
            background: rgba(255, 255, 255, 0.18);
            border-radius: 999px;
            overflow: hidden;
        }
        .gg-bar-fill {
            height: 100%;
            border-radius: 999px;
            transition: width 0.4s ease;
        }

        /* Glass Sensor & Actuator Cards */
        .gg-card-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
            gap: 14px;
            margin: 10px 0 22px 0;
        }
        .gg-card {
            background: linear-gradient(180deg, rgba(30, 41, 59, 0.78) 0%, rgba(15, 23, 42, 0.92) 100%);
            border: 1px solid rgba(148, 163, 184, 0.18);
            border-radius: 16px;
            padding: 18px;
            box-shadow: 0 8px 22px rgba(0, 0, 0, 0.22);
            transition: transform 0.2s ease, border-color 0.2s ease;
        }
        .gg-card:hover {
            transform: translateY(-2px);
            border-color: rgba(52, 211, 153, 0.45);
        }
        .gg-card-top {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 10px;
        }
        .gg-card-label {
            font-size: 0.78rem;
            color: #94a3b8;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.05em;
        }
        .gg-icon-badge {
            width: 34px;
            height: 34px;
            border-radius: 10px;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 1.05rem;
        }
        .gg-card-value {
            font-family: 'JetBrains Mono', monospace;
            font-size: 1.55rem;
            font-weight: 700;
            color: #f8fafc;
            margin-bottom: 8px;
        }
        .gg-card-sub {
            font-size: 0.78rem;
            color: #94a3b8;
            margin-top: 7px;
        }
        .gg-act-badge {
            display: inline-block;
            padding: 4px 10px;
            border-radius: 8px;
            font-size: 0.78rem;
            font-weight: 700;
            letter-spacing: 0.03em;
        }
        .gg-act-on { background: rgba(16, 185, 129, 0.22); color: #34d399; border: 1px solid rgba(52, 211, 153, 0.45); }
        .gg-act-off { background: rgba(148, 163, 184, 0.14); color: #94a3b8; border: 1px solid rgba(148, 163, 184, 0.25); }

        /* Login Card */
        .gg-login-box {
            background: linear-gradient(135deg, rgba(15, 23, 42, 0.96) 0%, rgba(6, 78, 59, 0.92) 100%);
            border: 1px solid rgba(52, 211, 153, 0.28);
            border-radius: 22px;
            padding: 32px 28px;
            color: #f8fafc;
            text-align: center;
            margin-top: 1.5rem;
            margin-bottom: 18px;
            box-shadow: 0 20px 44px rgba(0, 0, 0, 0.4);
        }
        .gg-login-logo {
            width: 62px;
            height: 62px;
            margin: 0 auto 14px auto;
            border-radius: 18px;
            background: linear-gradient(135deg, #10b981, #059669);
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 2rem;
            box-shadow: 0 10px 24px rgba(16, 185, 129, 0.35);
        }
        .gg-login-box h1 {
            margin: 0;
            font-size: 1.9rem;
            font-weight: 800;
            color: #ffffff;
        }
        .gg-login-box p {
            margin: 8px 0 14px 0;
            color: #cbd5e1;
            font-size: 0.94rem;
        }
        .gg-feature-chips {
            display: flex;
            justify-content: center;
            gap: 8px;
            flex-wrap: wrap;
        }
        .gg-chip {
            font-size: 0.75rem;
            font-weight: 600;
            padding: 4px 10px;
            border-radius: 999px;
            background: rgba(255, 255, 255, 0.08);
            color: #a7f3d0;
            border: 1px solid rgba(52, 211, 153, 0.25);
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

        client_id = f"greenhouse-dashboard-{int(time.time() * 1000) % 100000}"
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
                self.state.latest_sensors = {
                    **payload,
                    "received_at": now_iso,
                }
                if all(
                    k in payload
                    for k in ("temperature", "humidity", "soil_moisture", "light")
                ):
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
                    k in sensors
                    for k in ("temperature", "humidity", "soil_moisture", "light")
                ):
                    self.state.latest_sensors = {
                        **sensors,
                        "device_id": payload.get("device_id"),
                        "received_at": payload.get("received_at") or now_iso,
                    }
                    if (
                        self.state.history
                        and self.state.history[-1].get("prediction") is None
                    ):
                        self.state.history[-1]["prediction"] = payload.get("prediction")
                    else:
                        self.state.history.append(
                            {
                                "timestamp": payload.get("received_at")
                                or payload.get("timestamp")
                                or now_iso,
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
        """Publish a manual actuator command from the Admin Board."""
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
        """Inject a built-in simulated reading + ML prediction without external hardware."""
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
            "device_id": "cloud-simulator",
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
        pred_payload = {
            **ml_result,
            "sensors": sensors,
            "sensor_valid": True,
            "received_at": now_iso,
        }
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
                "latest_sensors": dict(self.state.latest_sensors)
                if self.state.latest_sensors
                else None,
                "latest_prediction": dict(self.state.latest_prediction)
                if self.state.latest_prediction
                else None,
                "latest_actuator": dict(self.state.latest_actuator)
                if self.state.latest_actuator
                else None,
                "bridge_health": dict(self.state.bridge_health)
                if self.state.bridge_health
                else None,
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
        client_id=f"greenhouseguard-cloud-bridge-{int(time.time()) % 10000}",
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
                    resp = _requests.get(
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
                            tg_handle_message(tg_token, int(chat_id), text, tg_state, gemini_key)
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
        broker=broker,
        port=port,
        use_tls=use_tls,
        username=username,
        password=password,
        topics=topics,
    )


def render_login_screen() -> None:
    _, center, _ = st.columns([1, 1.4, 1])
    with center:
        st.markdown(
            """
            <div class="gg-login-box">
                <div class="gg-login-logo">🌱</div>
                <h1>GreenhouseGuard</h1>
                <p>Smart Environment Monitoring, IoT Automation &amp; Gemini Voice Assistant</p>
                <div class="gg-feature-chips">
                    <span class="gg-chip">ESP32 + EMQX TLS</span>
                    <span class="gg-chip">Random Forest AI</span>
                    <span class="gg-chip">Gemini Direct Audio</span>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        with st.form("login_form"):
            username = st.text_input("Username", placeholder="admin atau user")
            password = st.text_input("Password", type="password", placeholder="Masukkan password")
            submit = st.form_submit_button("Masuk ke Dashboard", use_container_width=True)

        if submit:
            account = AUTH_ACCOUNTS.get(username.strip().lower())
            if account and password == account["password"]:
                st.session_state["auth_role"] = account["role"]
                st.session_state["auth_name"] = account["display_name"]
                st.rerun()
            else:
                st.error("Username atau password salah.")

        with st.expander("Info Akun Demo (Admin & User)", expanded=False):
            st.markdown(
                "- **User (UX Fokus Pemantauan & AI):** `user` / `user123`\n"
                "- **Admin (Admin Board & Kontrol Penuh):** `admin` / `admin123`"
            )


def render_sidebar(role: str, display_name: str) -> tuple[str, int, bool, str, str, tuple[str, str, str, str], int, str, bool, bool, str]:
    st.sidebar.markdown(
        f"**Akun Aktif:** `{display_name}` (`{role.upper()}`)"
    )
    if st.sidebar.button("Logout", use_container_width=True):
        for k in ("auth_role", "auth_name"):
            st.session_state.pop(k, None)
        st.rerun()

    st.sidebar.divider()
    st.sidebar.header("Profil Tanaman")
    crop_name = st.sidebar.selectbox(
        "Pilih Tanaman",
        options=list(CROP_PROFILES.keys()),
        index=0,
        help="Saran Gemini AI akan menyesuaikan target suhu & kelembapan ideal tanaman ini.",
    )
    crop_info = CROP_PROFILES[crop_name]
    st.sidebar.caption(f"Target: {crop_info['temp']} | RH {crop_info['humidity']}")

    st.sidebar.divider()
    refresh_sec = st.sidebar.slider("Auto-refresh (detik)", min_value=1, max_value=10, value=2)

    st.sidebar.header("Suara & Asisten AI")
    enable_tts = st.sidebar.checkbox("Aktifkan Suara (TTS)", value=True)
    play_local_speaker = False

    broker = DEFAULT_BROKER
    port = DEFAULT_PORT
    use_tls = DEFAULT_USE_TLS
    username = DEFAULT_USERNAME
    password = DEFAULT_PASSWORD
    t_sensors, t_pred, t_act, t_health = TOPIC_SENSORS, TOPIC_PREDICTION, TOPIC_ACTUATOR, TOPIC_HEALTH
    gemini_api_key = _get_secret_or_env("GEMINI_API_KEY", "")

    if role == "admin":
        gemini_api_key = st.sidebar.text_input(
            "Gemini API Key",
            value=gemini_api_key,
            type="password",
            help="Dapat juga diset lewat environment variable GEMINI_API_KEY.",
        )
        play_local_speaker = st.sidebar.checkbox(
            "Putar di Speaker Perangkat (Pi/MAX98357A)",
            value=False,
        )

        st.sidebar.divider()
        st.sidebar.header("MQTT Connection (Admin)")
        broker = st.sidebar.text_input("Broker", value=DEFAULT_BROKER)
        port = int(st.sidebar.number_input("Port", min_value=1, max_value=65535, value=DEFAULT_PORT))
        use_tls = st.sidebar.checkbox("Use TLS", value=DEFAULT_USE_TLS)
        username = st.sidebar.text_input("Username", value=DEFAULT_USERNAME)
        password = st.sidebar.text_input("Password", value=DEFAULT_PASSWORD, type="password")

        with st.sidebar.expander("Topics", expanded=False):
            t_sensors = st.text_input("Sensors topic", value=TOPIC_SENSORS)
            t_pred = st.text_input("Prediction topic", value=TOPIC_PREDICTION)
            t_act = st.text_input("Actuator topic", value=TOPIC_ACTUATOR)
            t_health = st.text_input("Health topic", value=TOPIC_HEALTH)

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


def render_hero_header(role: str, display_name: str, snap: dict[str, Any]) -> None:
    mqtt_ok = snap["mqtt_connected"]
    role_cls = "gg-pill-admin" if role == "admin" else "gg-pill-user"
    conn_cls = "gg-pill-ok" if mqtt_ok else "gg-pill-bad"
    dot_cls = "gg-dot-live" if mqtt_ok else "gg-dot-off"
    conn_txt = "MQTT ONLINE" if mqtt_ok else "MQTT OFFLINE"

    st.markdown(
        f"""
        <div class="gg-hero">
            <div class="gg-brand">
                <div class="gg-brand-icon">🌱</div>
                <div>
                    <h1>GreenhouseGuard</h1>
                    <p>Smart Environment Monitoring, ML Automation &amp; Gemini Voice Assistant</p>
                </div>
            </div>
            <div class="gg-pills">
                <span class="gg-pill {role_cls}">{html.escape(display_name)}</span>
                <span class="gg-pill {conn_cls}"><span class="gg-dot {dot_cls}"></span>{conn_txt}</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_live_cards(snap: dict[str, Any]) -> None:
    sensors = snap["latest_sensors"]
    pred = snap["latest_prediction"]
    actuator = snap["latest_actuator"]
    act_source = actuator or pred

    # Friendly Status Banner
    if pred:
        label = str(pred.get("prediction", "Optimal"))
        conf = pred.get("confidence")
        conf_pct = round(float(conf) * 100, 1) if conf is not None else 0.0
        conf_txt = f"{conf_pct:.1f}%" if conf is not None else "N/A"
        bg, badge, title, desc = STATUS_THEME.get(
            label,
            ("linear-gradient(135deg, #334155, #475569)", "#64748b", label, "Status lingkungan terkini."),
        )
        st.markdown(
            f"""
            <div class="gg-status-banner" style="background: {bg};">
                <div>
                    <span class="gg-pill" style="background: {badge}; color: #ffffff;">{html.escape(label)}</span>
                    <h2>{html.escape(title)}</h2>
                    <p>{html.escape(desc)}</p>
                </div>
                <div class="gg-conf-box">
                    <div class="gg-conf-label">Keyakinan Model AI</div>
                    <div class="gg-conf-val">{conf_txt}</div>
                    <div class="gg-bar-track">
                        <div class="gg-bar-fill" style="width: {min(100.0, max(0.0, conf_pct))}%; background: #ffffff;"></div>
                    </div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    else:
        st.info("Menunggu data sensor & prediksi AI dari ESP32 / simulator...")

    # Sensor + Actuator HTML Cards with visual progress bars
    if sensors:
        t_val = float(sensors["temperature"])
        h_val = float(sensors["humidity"])
        s_val = int(round(float(sensors["soil_moisture"])))
        l_val = int(round(float(sensors["light"])))
        temp, hum, soil, light = f"{t_val:.1f} °C", f"{h_val:.1f} %", f"{s_val}", f"{l_val}"
        t_pct = min(100.0, max(0.0, (t_val / 60.0) * 100.0))
        h_pct = min(100.0, max(0.0, h_val))
        s_pct = min(100.0, max(0.0, (s_val / 4095.0) * 100.0))
        l_pct = min(100.0, max(0.0, (l_val / 4095.0) * 100.0))
    else:
        temp = hum = soil = light = "—"
        t_pct = h_pct = s_pct = l_pct = 0.0

    vent = str((act_source or {}).get("ventilation", "NORMAL"))
    pump = str((act_source or {}).get("pump", "OFF"))
    vent_open = vent == "OPEN"
    pump_on = pump == "ON"
    vent_txt = "TERBUKA (90°)" if vent_open else "TERTUTUP (0°)"
    pump_txt = "MENYALA" if pump_on else "MATI"
    vent_badge = "gg-act-on" if vent_open else "gg-act-off"
    pump_badge = "gg-act-on" if pump_on else "gg-act-off"

    st.markdown(
        f"""
        <div class="gg-card-grid">
            <div class="gg-card">
                <div class="gg-card-top">
                    <span class="gg-card-label">Suhu Udara</span>
                    <span class="gg-icon-badge" style="background: rgba(249, 115, 22, 0.18);">🌡️</span>
                </div>
                <div class="gg-card-value">{temp}</div>
                <div class="gg-bar-track"><div class="gg-bar-fill" style="width:{t_pct:.0f}%; background:#f97316;"></div></div>
                <div class="gg-card-sub">DHT11/DHT22 • Skala 0–60 °C</div>
            </div>
            <div class="gg-card">
                <div class="gg-card-top">
                    <span class="gg-card-label">Kelembapan Udara</span>
                    <span class="gg-icon-badge" style="background: rgba(59, 130, 246, 0.18);">💧</span>
                </div>
                <div class="gg-card-value">{hum}</div>
                <div class="gg-bar-track"><div class="gg-bar-fill" style="width:{h_pct:.0f}%; background:#3b82f6;"></div></div>
                <div class="gg-card-sub">Relative Humidity • 0–100%</div>
            </div>
            <div class="gg-card">
                <div class="gg-card-top">
                    <span class="gg-card-label">Kelembapan Tanah</span>
                    <span class="gg-icon-badge" style="background: rgba(16, 185, 129, 0.18);">🪴</span>
                </div>
                <div class="gg-card-value">{soil} <span style="font-size:0.8rem;color:#94a3b8;">ADC</span></div>
                <div class="gg-bar-track"><div class="gg-bar-fill" style="width:{s_pct:.0f}%; background:#10b981;"></div></div>
                <div class="gg-card-sub">0 = Basah • 4095 = Kering</div>
            </div>
            <div class="gg-card">
                <div class="gg-card-top">
                    <span class="gg-card-label">Intensitas Cahaya</span>
                    <span class="gg-icon-badge" style="background: rgba(234, 179, 8, 0.18);">☀️</span>
                </div>
                <div class="gg-card-value">{light} <span style="font-size:0.8rem;color:#94a3b8;">ADC</span></div>
                <div class="gg-bar-track"><div class="gg-bar-fill" style="width:{l_pct:.0f}%; background:#eab308;"></div></div>
                <div class="gg-card-sub">0 = Terang • 4095 = Gelap</div>
            </div>
            <div class="gg-card">
                <div class="gg-card-top">
                    <span class="gg-card-label">Ventilasi Servo</span>
                    <span class="gg-icon-badge" style="background: rgba(139, 92, 246, 0.18);">🪟</span>
                </div>
                <div style="margin: 6px 0 10px 0;"><span class="gg-act-badge {vent_badge}">{vent_txt}</span></div>
                <div class="gg-card-sub">GPIO 18 • 360° Servo</div>
            </div>
            <div class="gg-card">
                <div class="gg-card-top">
                    <span class="gg-card-label">Pompa Irigasi</span>
                    <span class="gg-icon-badge" style="background: rgba(6, 182, 212, 0.18);">🚿</span>
                </div>
                <div style="margin: 6px 0 10px 0;"><span class="gg-act-badge {pump_badge}">{pump_txt}</span></div>
                <div class="gg-card-sub">GPIO 23 • Batas Aman 10 dtk</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # Historical Charts
    history = snap["history"]
    if history:
        hist_df = pd.DataFrame(history)
        hist_df["timestamp"] = pd.to_datetime(hist_df["timestamp"], errors="coerce")
        hist_df = hist_df.dropna(subset=["timestamp"]).sort_values("timestamp")
        chart_df = hist_df.set_index("timestamp")

        c1, c2 = st.columns(2)
        with c1:
            st.markdown("**Tren Suhu (°C) & Kelembapan Udara (%)**")
            st.line_chart(chart_df[["temperature", "humidity"]])
        with c2:
            st.markdown("**Tren Kelembapan Tanah & Cahaya (ADC)**")
            st.line_chart(chart_df[["soil_moisture", "light"]])


def render_pwa_and_audio_banner(enable_tts: bool, crop_name: str) -> None:
    audio_pill = "🔊 Suara AI Aktif" if enable_tts else "🔇 Suara AI Mute"
    with st.expander(f"📲 Install sebagai Aplikasi HP (PWA)  •  {audio_pill}  •  🌱 {crop_name}", expanded=False):
        st.markdown(
            "- **Android (Chrome):** Ketuk menu **⋮** di kanan atas → **Add to Home screen / Install app**.\n"
            "- **iPhone (Safari):** Ketuk ikon **Share** → **Add to Home Screen**.\n"
            "- **Audio TTS:** Jawaban Gemini otomatis dibacakan jika toggle *Aktifkan Suara (TTS)* di sidebar menyala."
        )


def render_admin_board(worker: DashboardMQTTWorker) -> None:
    snap = worker.snapshot()
    pred = snap["latest_prediction"]
    actuator = snap["latest_actuator"]
    health = snap["bridge_health"]
    age_sec = snap["message_age_sec"]

    st.subheader("🛠️ Admin Control & Diagnostics Board")

    # 1. System Health Metrics
    h1, h2, h3, h4 = st.columns(4)
    h1.metric("MQTT Broker", "Connected" if snap["mqtt_connected"] else "Disconnected")
    bridge_status = (health or {}).get("status", "unknown")
    model_ver = (health or {}).get("model_version") or (pred or {}).get("model_version") or "-"
    h2.metric("Inference Bridge", str(bridge_status).upper(), delta=f"Model v{model_ver}")
    sensor_valid = True if pred is None else bool(pred.get("sensor_valid", True))
    h3.metric("Sensor Validation", "Valid" if sensor_valid else "Invalid / Fallback")
    h4.metric("Last Telemetry", "Waiting..." if age_sec is None else f"{age_sec:.1f}s ago")

    if snap["mqtt_error"]:
        st.error(f"MQTT Error: {snap['mqtt_error']}")

    # 1b. Built-in Cloud Simulation Mode (works without laptop/hardware)
    st.markdown("**🧪 Built-in Simulation Mode (Demo Tanpa Hardware/Laptop):**")
    sim_col1, sim_col2 = st.columns([2, 1])
    with sim_col1:
        sim_scenario = st.selectbox(
            "Pilih Skenario Lingkungan",
            options=[
                "Optimal",
                "Heat_Stress",
                "Water_Stress",
                "Low_Light",
                "Multiple_Stress",
                "Overwatered",
                "Soil_Out_Of_Pot",
            ],
            key="admin_sim_scenario",
        )
    with sim_col2:
        st.write("")
        st.write("")
        if st.button("🚀 Simulasikan Sekarang", use_container_width=True):
            res = worker.inject_simulation(sim_scenario)
            st.toast(f"Simulasi {res['prediction']} aktif di Dashboard!", icon="🧪")

    # 2. Manual Actuator Override via MQTT
    st.markdown("**Kontrol Manual Aktuator (Kirim Perintah MQTT ke ESP32):**")
    o1, o2, o3, o4 = st.columns(4)
    if o1.button("🔓 Buka Ventilasi (OPEN)", use_container_width=True):
        cur_pump = (actuator or pred or {}).get("pump", "OFF")
        worker.publish_actuator_override("OPEN", cur_pump)
        st.toast("Perintah OPEN dikirim ke ESP32!", icon="🪟")
    if o2.button("🔒 Tutup Ventilasi (NORMAL)", use_container_width=True):
        cur_pump = (actuator or pred or {}).get("pump", "OFF")
        worker.publish_actuator_override("NORMAL", cur_pump)
        st.toast("Perintah NORMAL dikirim ke ESP32!", icon="🪟")
    if o3.button("💧 Nyalakan Pompa (ON)", use_container_width=True):
        cur_vent = (actuator or pred or {}).get("ventilation", "NORMAL")
        worker.publish_actuator_override(cur_vent, "ON")
        st.toast("Perintah Pompa ON dikirim ke ESP32!", icon="🚿")
    if o4.button("🛑 Matikan Pompa (OFF)", use_container_width=True):
        cur_vent = (actuator or pred or {}).get("ventilation", "NORMAL")
        worker.publish_actuator_override(cur_vent, "OFF")
        st.toast("Perintah Pompa OFF dikirim ke ESP32!", icon="🛑")

    # 3. ML Class Probabilities & Telemetry Logs
    col_prob, col_log = st.columns([1, 1.4])
    with col_prob:
        st.markdown("**Distribusi Probabilitas RandomForest:**")
        probs = (pred or {}).get("probabilities")
        if isinstance(probs, dict) and probs:
            prob_df = (
                pd.DataFrame({"Class": list(probs.keys()), "Probability": list(probs.values())})
                .sort_values("Probability", ascending=False)
                .set_index("Class")
            )
            st.bar_chart(prob_df)
        else:
            st.caption("Belum ada probabilitas prediksi.")

    with col_log:
        st.markdown("**Log Telemetry Terbaru & Ekspor CSV:**")
        history = snap["history"]
        if history:
            hist_df = pd.DataFrame(history).sort_values("timestamp", ascending=False)
            st.dataframe(hist_df.head(20), use_container_width=True, hide_index=True)
            st.download_button(
                "⬇️ Download Log Telemetry (.csv)",
                data=hist_df.to_csv(index=False).encode("utf-8"),
                file_name="greenhouse_live_log.csv",
                mime="text/csv",
                use_container_width=True,
            )
        else:
            st.caption("Belum ada log telemetry.")


def render_ai_assistant(
    worker: DashboardMQTTWorker,
    gemini_api_key: str,
    enable_tts: bool,
    play_local_speaker: bool,
    crop_name: str,
) -> None:
    st.divider()
    st.subheader("🤖 AI Agronomist & Voice Assistant (Gemini)")
    st.caption(
        f"Model: `{DEFAULT_GEMINI_MODEL}` | Tanaman: **{crop_name}** | RandomForest tetap mengendalikan servo & pompa; "
        "Gemini menjelaskan kondisi, saran perawatan, dan interaksi suara."
    )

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

    st.markdown("**5 Pertanyaan Cepat (Tap untuk Tanya):**")
    selected_question: str | None = None
    btn_cols = st.columns(2)
    for idx, (btn_label, full_q) in enumerate(TEMPLATE_QUESTIONS):
        with btn_cols[idx % 2]:
            if st.button(btn_label, key=f"tpl_q_{idx}", use_container_width=True):
                selected_question = full_q

    st.markdown("**Tanya Langsung Lewat Suara (Direct Audio ke Gemini):**")
    recorded_audio = st.audio_input("Tekan ikon mikrofon untuk merekam pertanyaan", key="voice_prompt")

    with st.form("custom_ai_form", clear_on_submit=True):
        custom_q = st.text_input("Atau ketik pertanyaan lain:", placeholder="Contoh: Apakah suhu sekarang aman untuk tanaman ini?")
        submitted = st.form_submit_button("Kirim Pertanyaan", use_container_width=True)
        if submitted and custom_q.strip():
            selected_question = custom_q.strip()

    if selected_question:
        with st.spinner("Menghubungi Gemini AI..."):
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
                st.error(f"Gagal memproses Gemini API: {exc}")

    elif recorded_audio is not None:
        audio_bytes = recorded_audio.getvalue()
        audio_sig = hash(audio_bytes)
        if st.session_state.get("last_audio_sig") != audio_sig and audio_bytes:
            st.session_state["last_audio_sig"] = audio_sig
            with st.spinner("Mengirim audio langsung ke Gemini (Direct Audio)..."):
                try:
                    mime_type = getattr(recorded_audio, "type", None) or "audio/wav"
                    answer = ask_gemini_audio(audio_bytes, mime_type, context, api_key=gemini_api_key)
                    audio_bytes_out = synthesize_speech_mp3(answer) if (enable_tts and answer) else None
                    if audio_bytes_out and play_local_speaker:
                        ok, msg = play_audio_on_device(audio_bytes_out)
                        st.toast(msg, icon="🔊" if ok else "ℹ️")
                    st.session_state["ai_chat_history"].append(
                        {"question": "🎤 Pertanyaan Suara (Direct Audio)", "answer": answer, "audio": audio_bytes_out}
                    )
                except Exception as exc:  # noqa: BLE001
                    st.error(f"Gagal memproses Direct Audio Gemini: {exc}")

    history_list = st.session_state["ai_chat_history"]
    if history_list:
        h_left, h_right = st.columns([3, 1])
        h_left.markdown(f"**Riwayat Percakapan ({len(history_list)}):**")
        if h_right.button("🗑️ Hapus Riwayat", use_container_width=True):
            st.session_state["ai_chat_history"] = []
            st.rerun()

        for idx, turn in enumerate(history_list):
            is_latest = idx == len(history_list) - 1
            with st.chat_message("user"):
                st.write(turn["question"])
            with st.chat_message("assistant"):
                st.write(turn["answer"])
                if turn.get("audio"):
                    st.audio(turn["audio"], format="audio/mp3", autoplay=is_latest)


def main() -> None:
    inject_pwa_support()
    inject_custom_css()
    start_embedded_backend_services()

    role = st.session_state.get("auth_role")
    display_name = st.session_state.get("auth_name", "Guest")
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
        tab_monitor, tab_admin = st.tabs(["📊 Live Monitor & AI", "🛠️ Admin Board"])
        with tab_monitor:
            @st.fragment(run_every=refresh_sec)
            def _live_admin_monitor() -> None:
                snap = worker.snapshot()
                render_hero_header(role, display_name, snap)
                render_live_cards(snap)

            _live_admin_monitor()
            render_pwa_and_audio_banner(enable_tts, crop_name)
            render_ai_assistant(worker, gemini_api_key, enable_tts, play_local_speaker, crop_name)

        with tab_admin:
            render_admin_board(worker)
    else:
        @st.fragment(run_every=refresh_sec)
        def _live_user_monitor() -> None:
            snap = worker.snapshot()
            render_hero_header(role, display_name, snap)
            render_live_cards(snap)

        _live_user_monitor()
        render_pwa_and_audio_banner(enable_tts, crop_name)
        render_ai_assistant(worker, gemini_api_key, enable_tts, play_local_speaker, crop_name)


if __name__ == "__main__":
    main()
