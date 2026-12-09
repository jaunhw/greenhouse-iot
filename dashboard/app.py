"""Streamlit live monitoring dashboard for GreenhouseGuard.

Subscribes to MQTT telemetry, ML predictions, actuator commands, and inference
bridge health published by the ESP32 and backend/mqtt_bridge.py.
"""

from __future__ import annotations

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

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from backend.mqtt_config import load_mqtt_config

_MQTT_DEFAULTS = load_mqtt_config()

st.set_page_config(
    page_title="GreenhouseGuard Dashboard",
    page_icon="🌱",
    layout="wide",
)

DEFAULT_BROKER = os.getenv("MQTT_BROKER", str(_MQTT_DEFAULTS["broker"]))
DEFAULT_PORT = int(os.getenv("MQTT_PORT", str(_MQTT_DEFAULTS["port"])))
DEFAULT_USE_TLS = os.getenv("MQTT_USE_TLS", str(_MQTT_DEFAULTS["use_tls"])).lower() in {"1", "true", "yes"}
DEFAULT_USERNAME = os.getenv("MQTT_USERNAME") or str(_MQTT_DEFAULTS.get("username") or "")
DEFAULT_PASSWORD = os.getenv("MQTT_PASSWORD") or str(_MQTT_DEFAULTS.get("password") or "")

TOPIC_SENSORS = os.getenv("MQTT_TOPIC_SENSORS", str(_MQTT_DEFAULTS["topic_sensors"]))
TOPIC_PREDICTION = os.getenv("MQTT_TOPIC_PREDICTION", str(_MQTT_DEFAULTS["topic_prediction"]))
TOPIC_ACTUATOR = os.getenv("MQTT_TOPIC_ACTUATOR", str(_MQTT_DEFAULTS["topic_actuator"]))
TOPIC_HEALTH = os.getenv("MQTT_TOPIC_HEALTH", str(_MQTT_DEFAULTS["topic_health"]))

STALE_THRESHOLD_SEC = float(os.getenv("SENSOR_STALE_TIMEOUT_SEC", "15.0"))

CLASS_COLORS: dict[str, str] = {
    "Optimal": "green",
    "Heat_Stress": "orange",
    "Water_Stress": "blue",
    "Low_Light": "violet",
    "Multiple_Stress": "red",
    "Overwatered": "blue",
    "Soil_Out_Of_Pot": "orange",
    "SAFE_FALLBACK": "red",
}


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
    """Manages a persistent background paho-mqtt subscription loop."""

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
        except Exception as exc:  # noqa: BLE001 - surface connection issues in UI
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
                    # Enrich the latest sensor point if it has no prediction yet; otherwise append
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


def render_sidebar() -> tuple[str, int, bool, str, str, tuple[str, str, str, str], int]:
    st.sidebar.header("MQTT Connection")
    broker = st.sidebar.text_input("Broker", value=DEFAULT_BROKER)
    port = int(st.sidebar.number_input("Port", min_value=1, max_value=65535, value=DEFAULT_PORT))
    use_tls = st.sidebar.checkbox("Use TLS", value=DEFAULT_USE_TLS)
    username = st.sidebar.text_input("Username (optional)", value=DEFAULT_USERNAME)
    password = st.sidebar.text_input("Password (optional)", value=DEFAULT_PASSWORD, type="password")

    with st.sidebar.expander("Topics", expanded=False):
        t_sensors = st.text_input("Sensors topic", value=TOPIC_SENSORS)
        t_pred = st.text_input("Prediction topic", value=TOPIC_PREDICTION)
        t_act = st.text_input("Actuator topic", value=TOPIC_ACTUATOR)
        t_health = st.text_input("Health topic", value=TOPIC_HEALTH)

    refresh_sec = st.sidebar.slider("Auto-refresh (seconds)", min_value=1, max_value=10, value=2)

    if st.sidebar.button("Reconnect MQTT"):
        st.cache_resource.clear()
        st.rerun()

    return broker, port, use_tls, username, password, (t_sensors, t_pred, t_act, t_health), refresh_sec


def render_dashboard_body(worker: DashboardMQTTWorker) -> None:
    snap = worker.snapshot()
    sensors = snap["latest_sensors"]
    pred = snap["latest_prediction"]
    actuator = snap["latest_actuator"]
    health = snap["bridge_health"]
    age_sec = snap["message_age_sec"]

    # --- System Health Row ---
    st.subheader("System Health")
    h1, h2, h3, h4 = st.columns(4)

    mqtt_ok = snap["mqtt_connected"]
    h1.metric("MQTT Broker", "Connected" if mqtt_ok else "Disconnected")

    bridge_status = (health or {}).get("status", "unknown")
    model_ver = (health or {}).get("model_version") or (pred or {}).get("model_version") or "-"
    h2.metric("Inference Bridge", str(bridge_status).upper(), delta=f"Model v{model_ver}")

    sensor_valid = True if pred is None else bool(pred.get("sensor_valid", True))
    h3.metric("Sensor Data", "Valid" if sensor_valid else "Invalid / Fallback")

    if age_sec is None:
        h4.metric("Last Message", "Waiting...")
    else:
        freshness = "Live" if age_sec <= STALE_THRESHOLD_SEC else "Stale"
        h4.metric("Last Message", f"{age_sec:.1f}s ago", delta=freshness)

    if snap["mqtt_error"]:
        st.error(f"MQTT connection error: {snap['mqtt_error']}")
    elif bridge_status == "offline":
        st.warning("Python inference bridge is offline — ESP32 should hold safe pump-OFF fallback.")
    elif age_sec is not None and age_sec > STALE_THRESHOLD_SEC:
        st.warning(
            f"No sensor or prediction telemetry received for {age_sec:.1f}s "
            f"(stale threshold: {STALE_THRESHOLD_SEC:.0f}s)."
        )

    st.divider()

    # --- Live Sensors ---
    st.subheader("Live Sensor Readings")
    if sensors is None:
        st.info(
            "Waiting for live ESP32 messages on `greenhouse/sensors` or "
            "`greenhouse/prediction`. Start `backend/mqtt_bridge.py` and power on the ESP32."
        )
    else:
        s1, s2, s3, s4 = st.columns(4)
        s1.metric("Temperature", f"{float(sensors['temperature']):.1f} °C")
        s2.metric("Air Humidity", f"{float(sensors['humidity']):.1f} %")
        s3.metric("Soil Moisture", f"{int(round(float(sensors['soil_moisture'])))} ADC")
        s4.metric("Ambient Light", f"{int(round(float(sensors['light'])))} ADC")

    st.divider()

    # --- AI Classification & Actuator Status ---
    col_ai, col_act = st.columns(2)

    with col_ai:
        st.subheader("AI Classification")
        if pred is None:
            st.caption("No prediction received yet.")
        else:
            label = str(pred.get("prediction", "Unknown"))
            conf = pred.get("confidence")
            dash_status = pred.get("dashboard_status", "")
            color = CLASS_COLORS.get(label, "gray")

            conf_str = f"{float(conf) * 100:.1f}%" if conf is not None else "N/A"
            st.markdown(f"### :{color}[{label}]")
            st.write(f"**Confidence:** {conf_str}" + (f" — {dash_status}" if dash_status else ""))

            if not pred.get("sensor_valid", True) and pred.get("error"):
                st.error(f"Sensor validation error: {pred['error']}")

            probs = pred.get("probabilities")
            if isinstance(probs, dict) and probs:
                prob_df = (
                    pd.DataFrame(
                        {"Class": list(probs.keys()), "Probability": list(probs.values())}
                    )
                    .sort_values("Probability", ascending=False)
                    .set_index("Class")
                )
                st.bar_chart(prob_df)

    with col_act:
        st.subheader("Actuator Status")
        act_source = actuator or pred
        if act_source is None:
            st.caption("No actuator state received yet.")
        else:
            vent = str(act_source.get("ventilation", "NORMAL"))
            pump = str(act_source.get("pump", "OFF"))
            a1, a2 = st.columns(2)
            a1.metric("Ventilation Flap", vent)
            a2.metric("Water Pump", pump)

            if act_source.get("safety_override"):
                st.warning(
                    f"Safety override active: `{act_source.get('reason', 'unknown')}`"
                )
            elif act_source.get("reason"):
                st.caption(f"Command reason: `{act_source['reason']}`")

            if act_source.get("timestamp"):
                st.caption(f"Updated (UTC): `{act_source['timestamp']}`")

    st.divider()

    # --- Historical Time-Series Charts ---
    st.subheader("Historical Sensor Trends")
    history = snap["history"]
    if not history:
        st.caption("Historical charts will appear once telemetry arrives.")
    else:
        hist_df = pd.DataFrame(history)
        hist_df["timestamp"] = pd.to_datetime(hist_df["timestamp"], errors="coerce")
        hist_df = hist_df.dropna(subset=["timestamp"]).sort_values("timestamp")
        chart_df = hist_df.set_index("timestamp")

        c1, c2 = st.columns(2)
        with c1:
            st.markdown("**Temperature (°C) & Humidity (%)**")
            st.line_chart(chart_df[["temperature", "humidity"]])
        with c2:
            st.markdown("**Soil Moisture & Light (12-bit ADC)**")
            st.line_chart(chart_df[["soil_moisture", "light"]])

        with st.expander("Recent Readings & Predictions", expanded=False):
            st.dataframe(
                hist_df.sort_values("timestamp", ascending=False).head(50),
                use_container_width=True,
                hide_index=True,
            )


def main() -> None:
    st.title("GreenhouseGuard — Smart Greenhouse Monitor")
    broker, port, use_tls, username, password, topics, refresh_sec = render_sidebar()
    worker = get_mqtt_worker(broker, port, use_tls, username, password, topics)

    @st.fragment(run_every=refresh_sec)
    def _live_panel() -> None:
        render_dashboard_body(worker)

    _live_panel()


if __name__ == "__main__":
    main()
