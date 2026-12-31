r"""Virtual ESP32 sensor simulator for testing GreenhouseGuard without hardware.

Publishes realistic sensor payloads to MQTT (using mqtt_config.json) so you can
test backend/mqtt_bridge.py (RandomForest), dashboard/app.py, and the Gemini
AI Voice Assistant end-to-end while away from physical hardware.

Usage:
    .\.venv\Scripts\python.exe backend/simulate_esp32.py
    .\.venv\Scripts\python.exe backend/simulate_esp32.py --scenario Heat_Stress
"""

from __future__ import annotations

import argparse
import json
import random
import ssl
import sys
import threading
import time
from pathlib import Path

import paho.mqtt.client as mqtt

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.mqtt_config import load_mqtt_config

# Preset sensor profiles matching dataset/greenhouse_dataset.csv distributions
SCENARIOS: dict[str, dict[str, float]] = {
    "Optimal": {"temperature": 42.2, "humidity": 34.0, "soil_moisture": 1147, "light": 0},
    "Heat_Stress": {"temperature": 48.1, "humidity": 20.1, "soil_moisture": 1401, "light": 0},
    "Water_Stress": {"temperature": 41.9, "humidity": 37.7, "soil_moisture": 2400, "light": 0},
    "Low_Light": {"temperature": 30.1, "humidity": 97.9, "soil_moisture": 1494, "light": 4054},
    "Multiple_Stress": {"temperature": 30.3, "humidity": 99.5, "soil_moisture": 2609, "light": 4095},
    "Overwatered": {"temperature": 42.1, "humidity": 34.3, "soil_moisture": 906, "light": 0},
    "Soil_Out_Of_Pot": {"temperature": 40.0, "humidity": 50.0, "soil_moisture": 3616, "light": 1365},
}


def _create_client(client_id: str) -> mqtt.Client:
    if hasattr(mqtt, "CallbackAPIVersion"):
        return mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=client_id,
        )
    return mqtt.Client(client_id=client_id)


def main() -> None:
    parser = argparse.ArgumentParser(description="Simulate ESP32 GreenhouseGuard telemetry over MQTT.")
    parser.add_argument(
        "--scenario",
        choices=list(SCENARIOS.keys()),
        default="Optimal",
        help="Initial scenario preset to simulate (default: Optimal).",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=2.0,
        help="Publish interval in seconds (default: 2.0).",
    )
    args = parser.parse_args()

    cfg = load_mqtt_config()
    broker = str(cfg["broker"])
    port = int(cfg["port"])
    use_tls = bool(cfg.get("use_tls"))
    username = cfg.get("username") or None
    password = cfg.get("password") or None
    topic_sensors = str(cfg["topic_sensors"])
    topic_actuator = str(cfg["topic_actuator"])

    current_scenario = args.scenario
    stop_event = threading.Event()
    lock = threading.Lock()

    client = _create_client("esp32-greenhouse-simulator")
    if username:
        client.username_pw_set(username, password)
    if use_tls:
        client.tls_set(cert_reqs=ssl.CERT_REQUIRED, tls_version=ssl.PROTOCOL_TLS_CLIENT)

    def on_connect(_c, _u, _f, rc, _p=None):
        if rc == 0:
            print(f"[SIM] Connected to {broker}:{port} (TLS={use_tls})")
            _c.subscribe(topic_actuator, qos=1)
        else:
            print(f"[SIM] Connect failed rc={rc}")

    def on_message(_c, _u, msg):
        try:
            data = json.loads(msg.payload.decode("utf-8"))
            print(
                f"[ACTUATOR] pred={data.get('prediction')} | "
                f"vent={data.get('ventilation')} | pump={data.get('pump')} "
                f"({data.get('reason')})"
            )
        except Exception:
            pass

    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(broker, port, keepalive=60)
    client.loop_start()

    scenario_names = list(SCENARIOS.keys())
    print("\nVirtual ESP32 Simulator ready! Press number + Enter anytime to switch scenario:")
    for idx, name in enumerate(scenario_names, start=1):
        print(f"  [{idx}] {name}")
    print("  [q] Quit\n")

    def input_loop() -> None:
        nonlocal current_scenario
        while not stop_event.is_set():
            try:
                cmd = sys.stdin.readline().strip()
            except OSError:
                break
            if not cmd:
                continue
            if cmd.lower() in {"q", "quit", "exit"}:
                stop_event.set()
                break
            if cmd.isdigit() and 1 <= int(cmd) <= len(scenario_names):
                with lock:
                    current_scenario = scenario_names[int(cmd) - 1]
                print(f"\n>>> Switched scenario to: {current_scenario}\n")
            elif cmd in SCENARIOS:
                with lock:
                    current_scenario = cmd
                print(f"\n>>> Switched scenario to: {current_scenario}\n")

    threading.Thread(target=input_loop, daemon=True).start()

    try:
        while not stop_event.is_set():
            with lock:
                name = current_scenario
                base = SCENARIOS[name]

            payload = {
                "device_id": "esp32-simulator-01",
                "temperature": round(base["temperature"] + random.uniform(-0.3, 0.3), 2),
                "humidity": round(min(100.0, max(0.0, base["humidity"] + random.uniform(-0.5, 0.5))), 2),
                "soil_moisture": int(max(0, min(4095, base["soil_moisture"] + random.randint(-15, 15)))),
                "light": int(max(0, min(4095, base["light"] + random.randint(0, 10) if base["light"] < 4085 else base["light"]))),
            }
            client.publish(topic_sensors, json.dumps(payload), qos=1)
            print(f"[SENSOR:{name}] {payload}")
            stop_event.wait(args.interval)
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        client.loop_stop()
        client.disconnect()
        print("\nSimulator stopped.")


if __name__ == "__main__":
    main()
