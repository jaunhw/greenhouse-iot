"""MQTT bridge connecting ESP32 sensor telemetry, ML inference, and actuator control.

Subscribes to sensor readings from the ESP32, delegates classification to
GreenhousePredictor, enforces pump/servo safety protections around the ML
output, and publishes predictions and actuator commands back over MQTT.
"""

from __future__ import annotations

import json
import logging
import os
import signal
import ssl
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import paho.mqtt.client as mqtt

try:
    from backend.inference import (
        FEATURE_ORDER,
        SAFE_DEFAULT_ACTUATOR,
        GreenhousePredictor,
        SensorValidationError,
    )
    from backend.mqtt_config import load_mqtt_config
except ImportError:
    from inference import (
        FEATURE_ORDER,
        SAFE_DEFAULT_ACTUATOR,
        GreenhousePredictor,
        SensorValidationError,
    )
    from mqtt_config import load_mqtt_config

_MQTT_DEFAULTS = load_mqtt_config()

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("greenhouse.mqtt_bridge")


@dataclass(frozen=True)
class BridgeConfig:
    """Runtime MQTT and safety settings loaded from environment variables."""

    broker: str = os.getenv("MQTT_BROKER", str(_MQTT_DEFAULTS["broker"]))
    port: int = int(os.getenv("MQTT_PORT", str(_MQTT_DEFAULTS["port"])))
    username: str | None = os.getenv("MQTT_USERNAME") or _MQTT_DEFAULTS.get("username") or None
    password: str | None = os.getenv("MQTT_PASSWORD") or _MQTT_DEFAULTS.get("password") or None
    use_tls: bool = os.getenv("MQTT_USE_TLS", str(_MQTT_DEFAULTS["use_tls"])).lower() in {"1", "true", "yes"}
    client_id: str = os.getenv("MQTT_CLIENT_ID", "greenhouseguard-python-bridge")

    topic_sensors: str = os.getenv("MQTT_TOPIC_SENSORS", str(_MQTT_DEFAULTS["topic_sensors"]))
    topic_prediction: str = os.getenv("MQTT_TOPIC_PREDICTION", str(_MQTT_DEFAULTS["topic_prediction"]))
    topic_actuator: str = os.getenv("MQTT_TOPIC_ACTUATOR", str(_MQTT_DEFAULTS["topic_actuator"]))
    topic_health: str = os.getenv("MQTT_TOPIC_HEALTH", str(_MQTT_DEFAULTS["topic_health"]))

    # Safety & rate-limiting parameters (Section 14 of project handoff).
    stability_count: int = int(os.getenv("PREDICTION_STABILITY_COUNT", "2"))
    min_command_interval_sec: float = float(os.getenv("MIN_COMMAND_INTERVAL_SEC", "5.0"))
    max_pump_on_sec: float = float(os.getenv("MAX_PUMP_ON_SEC", "10.0"))
    pump_cooldown_sec: float = float(os.getenv("PUMP_COOLDOWN_SEC", "20.0"))
    sensor_stale_timeout_sec: float = float(os.getenv("SENSOR_STALE_TIMEOUT_SEC", "15.0"))


class ActuatorSafetyGuard:
    """Applies safety interlocks around ML-predicted actuator commands.

    Protections enforced (Section 14):
      - Prediction stability window to ignore noisy single-reading spikes
      - Command rate limiting for servo/pump updates
      - Maximum continuous pump-on duration + settling cooldown
      - Safe pump-off fallback on stale/invalid sensor data
    """

    def __init__(self, config: BridgeConfig) -> None:
        self.cfg = config
        self.recent_predictions: deque[str] = deque(maxlen=max(1, config.stability_count))
        self.current_ventilation: str = SAFE_DEFAULT_ACTUATOR["ventilation"]
        self.current_pump: str = SAFE_DEFAULT_ACTUATOR["pump"]
        self.pump_started_at: float | None = None
        self.cooldown_until: float = 0.0
        self.last_command_sent_at: float | None = None
        self.last_valid_sensor_at: float | None = None
        self.in_stale_fallback: bool = False

    def _force_safe_state(self, reason: str, prediction: str = "SAFE_FALLBACK") -> dict[str, Any]:
        self.current_ventilation = SAFE_DEFAULT_ACTUATOR["ventilation"]
        self.current_pump = "OFF"
        self.pump_started_at = None
        return {
            "prediction": prediction,
            "ventilation": self.current_ventilation,
            "pump": "OFF",
            "safety_override": True,
            "reason": reason,
            "timestamp": utc_now_iso(),
        }

    def on_invalid_sensor(self, reason: str) -> dict[str, Any]:
        """Reset stability window and return safe pump-off command."""
        self.recent_predictions.clear()
        return self._force_safe_state(reason=reason)

    def check_stale(self, now: float | None = None) -> dict[str, Any] | None:
        """Return a safe fallback command if sensor telemetry has gone stale."""
        now = time.monotonic() if now is None else now
        if self.last_valid_sensor_at is None:
            return None
        elapsed = now - self.last_valid_sensor_at
        if elapsed > self.cfg.sensor_stale_timeout_sec and not self.in_stale_fallback:
            self.in_stale_fallback = True
            self.recent_predictions.clear()
            return self._force_safe_state(reason="stale_sensor_timeout")
        return None

    def evaluate(
        self, ml_result: dict[str, Any], now: float | None = None
    ) -> dict[str, Any] | None:
        """Determine the safe actuator command for an ML prediction, or None if rate-limited."""
        now = time.monotonic() if now is None else now
        self.last_valid_sensor_at = now
        self.in_stale_fallback = False

        predicted_label = ml_result["prediction"]
        desired_vent = ml_result["ventilation"]
        desired_pump = ml_result["pump"]

        self.recent_predictions.append(predicted_label)

        # Require N consecutive matching predictions before changing actuator states
        is_stable = (
            len(self.recent_predictions) == self.recent_predictions.maxlen
            and len(set(self.recent_predictions)) == 1
        )

        safety_override = False
        reason = "ml_prediction"

        if not is_stable:
            desired_vent = self.current_ventilation
            desired_pump = "OFF" if self.current_pump == "OFF" else self.current_pump
            safety_override = True
            reason = "awaiting_prediction_stability"

        # Enforce maximum pump-on duration and post-watering settling cooldown
        if self.current_pump == "ON" and self.pump_started_at is not None:
            if (now - self.pump_started_at) >= self.cfg.max_pump_on_sec:
                desired_pump = "OFF"
                self.cooldown_until = now + self.cfg.pump_cooldown_sec
                safety_override = True
                reason = "max_pump_duration_reached"

        if desired_pump == "ON" and now < self.cooldown_until:
            desired_pump = "OFF"
            safety_override = True
            reason = "pump_cooldown_active"

        interval_ok = (
            self.last_command_sent_at is None
            or (now - self.last_command_sent_at) >= self.cfg.min_command_interval_sec
        )

        # Always allow immediate pump shutoff for safety; rate-limit routine updates
        urgent_shutoff = self.current_pump == "ON" and desired_pump == "OFF"
        if not urgent_shutoff and not interval_ok:
            return None

        # Commit updated actuator state
        if desired_pump == "ON" and self.current_pump != "ON":
            self.pump_started_at = now
        elif desired_pump == "OFF":
            self.pump_started_at = None

        self.current_ventilation = desired_vent
        self.current_pump = desired_pump
        self.last_command_sent_at = now

        return {
            "prediction": predicted_label,
            "ventilation": desired_vent,
            "pump": desired_pump,
            "safety_override": safety_override,
            "reason": reason,
            "timestamp": utc_now_iso(),
        }


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _create_mqtt_client(client_id: str) -> mqtt.Client:
    """Create a paho-mqtt Client compatible with both v1.x and v2.x."""
    if hasattr(mqtt, "CallbackAPIVersion"):
        return mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=client_id,
        )
    return mqtt.Client(client_id=client_id)


class GreenhouseMQTTBridge:
    """Bridges MQTT sensor messages to Random Forest inference and actuator topics."""

    def __init__(
        self,
        config: BridgeConfig | None = None,
        predictor: GreenhousePredictor | None = None,
    ) -> None:
        self.cfg = config or BridgeConfig()
        self.predictor = predictor or GreenhousePredictor()
        self.guard = ActuatorSafetyGuard(self.cfg)
        self.running = False

        self.client = _create_mqtt_client(self.cfg.client_id)
        if self.cfg.username:
            self.client.username_pw_set(self.cfg.username, self.cfg.password)
        if self.cfg.use_tls:
            self.client.tls_set(cert_reqs=ssl.CERT_REQUIRED)

        # Last Will ensures dashboard/ESP32 know if inference disconnects unexpectedly
        lwt_payload = json.dumps(
            {
                "status": "offline",
                "safe_fallback": True,
                "timestamp": utc_now_iso(),
            }
        )
        self.client.will_set(self.cfg.topic_health, payload=lwt_payload, qos=1, retain=True)

        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message

    def _publish_json(self, topic: str, data: dict[str, Any], retain: bool = False) -> None:
        self.client.publish(topic, payload=json.dumps(data), qos=1, retain=retain)

    def _publish_health(self, status: str) -> None:
        self._publish_json(
            self.cfg.topic_health,
            {
                "status": status,
                "model_version": self.predictor.model_version,
                "timestamp": utc_now_iso(),
            },
            retain=True,
        )

    def _on_connect(self, client: mqtt.Client, userdata: Any, flags: Any, reason_code: Any, properties: Any = None) -> None:
        if str(reason_code) in {"0", "Success"}:
            logger.info(
                "Connected to MQTT broker %s:%s. Subscribing to %s",
                self.cfg.broker,
                self.cfg.port,
                self.cfg.topic_sensors,
            )
            client.subscribe(self.cfg.topic_sensors, qos=1)
            self._publish_health("online")
        else:
            logger.error("MQTT connection failed with reason code: %s", reason_code)

    def _on_disconnect(self, client: mqtt.Client, userdata: Any, *args: Any) -> None:
        logger.warning("Disconnected from MQTT broker.")

    def _publish_invalid_sensor_fallback(
        self,
        reason: str,
        error: str,
        timestamp: Any = None,
        device_id: Any = None,
    ) -> None:
        safe_cmd = self.guard.on_invalid_sensor(reason)
        self._publish_json(self.cfg.topic_actuator, safe_cmd)
        self._publish_json(
            self.cfg.topic_prediction,
            {
                "timestamp": timestamp or utc_now_iso(),
                "device_id": device_id,
                "sensor_valid": False,
                "error": error,
                **safe_cmd,
            },
        )

    def _on_message(self, client: mqtt.Client, userdata: Any, msg: mqtt.MQTTMessage) -> None:
        raw_text = msg.payload.decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            logger.warning("Malformed JSON on %s: %s", msg.topic, exc)
            self._publish_invalid_sensor_fallback(reason="malformed_json", error="malformed_json")
            return

        try:
            ml_result = self.predictor.predict(payload)
        except (SensorValidationError, ValueError) as exc:
            logger.warning("Invalid sensor data or inference error: %s", exc)
            ts = payload.get("timestamp") if isinstance(payload, dict) else None
            dev = (
                payload.get("device_id") or payload.get("trial_id")
                if isinstance(payload, dict)
                else None
            )
            self._publish_invalid_sensor_fallback(
                reason=str(exc),
                error=str(exc),
                timestamp=ts,
                device_id=dev,
            )
            return

        sensor_snapshot = {k: float(payload[k]) for k in FEATURE_ORDER}
        prediction_msg = {
            "timestamp": payload.get("timestamp", utc_now_iso()),
            "received_at": utc_now_iso(),
            "device_id": payload.get("device_id") or payload.get("trial_id") or "esp32",
            "sensors": sensor_snapshot,
            "sensor_valid": True,
            **ml_result,
        }
        self._publish_json(self.cfg.topic_prediction, prediction_msg)

        actuator_cmd = self.guard.evaluate(ml_result)
        if actuator_cmd is not None:
            self._publish_json(self.cfg.topic_actuator, actuator_cmd)
            logger.info(
                "Class=%s (conf=%s) -> vent=%s pump=%s [%s]",
                actuator_cmd["prediction"],
                ml_result["confidence"],
                actuator_cmd["ventilation"],
                actuator_cmd["pump"],
                actuator_cmd["reason"],
            )

    def run(self) -> None:
        """Start the MQTT network loop and monitor for stale sensor data."""
        self.running = True
        self.client.connect(self.cfg.broker, self.cfg.port, keepalive=60)
        self.client.loop_start()
        try:
            while self.running:
                stale_cmd = self.guard.check_stale()
                if stale_cmd is not None:
                    logger.warning("Sensor data stale; enforcing safe pump-off state.")
                    self._publish_json(self.cfg.topic_actuator, stale_cmd)
                time.sleep(1.0)
        finally:
            self._publish_health("offline")
            safe_cmd = self.guard.on_invalid_sensor("bridge_shutdown")
            self._publish_json(self.cfg.topic_actuator, safe_cmd)
            self.client.loop_stop()
            self.client.disconnect()
            logger.info("Greenhouse MQTT bridge stopped cleanly.")

    def stop(self) -> None:
        self.running = False


def main() -> None:
    bridge = GreenhouseMQTTBridge()

    def _handle_signal(signum: int, frame: Any) -> None:
        logger.info("Received signal %s, shutting down...", signum)
        bridge.stop()

    signal.signal(signal.SIGINT, _handle_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_signal)

    bridge.run()


if __name__ == "__main__":
    main()
