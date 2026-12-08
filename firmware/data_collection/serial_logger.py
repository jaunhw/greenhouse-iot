"""Serial-to-CSV logger for ESP32 GreenhouseGuard data collection.

Supports two workflows with firmware/data_collection/data_collection.ino:
  1. Live logging over USB Serial (default)
  2. Dumping offline LittleFS flash logs (--dump) after running untethered

Because only one program can hold a COM port open at a time, you can also
type ESP32 commands (TRIAL:..., LABEL:..., INTERVAL:..., DUMP, CLEAR, PAUSE,
START, STATUS) directly in this terminal while in live mode.

Usage:
    python firmware/data_collection/serial_logger.py --port COM3
    python firmware/data_collection/serial_logger.py --port COM3 --dump --clear-after-dump
    taskkill /F /IM serial-monitor.exe
    python serial_logger.py --port COM3 --dump
    python serial_logger.py --port COM3
"""

from __future__ import annotations

import argparse
import csv
import queue
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    import serial
    import serial.tools.list_ports
except ImportError as exc:
    raise SystemExit(
        "pyserial is required. Install it with: pip install pyserial"
    ) from exc

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "dataset" / "greenhouse_dataset.csv"
CSV_HEADER = [
    "timestamp",
    "trial_id",
    "temperature",
    "humidity",
    "soil_moisture",
    "light",
    "label",
]
VALID_LABELS = {
    "Optimal",
    "Heat_Stress",
    "Water_Stress",
    "Overwatered",
    "Low_Light",
    "Multiple_Stress",
    "Soil_Out_Of_Pot",
    "Test",
}


def select_serial_port(requested_port: str | None) -> str:
    """Return the requested serial port or prompt the user to choose one."""
    if requested_port:
        return requested_port

    ports = list(serial.tools.list_ports.comports())
    if not ports:
        raise SystemExit(
            "No serial ports found. Plug in your ESP32 via USB and try again."
        )

    if len(ports) == 1:
        port = ports[0].device
        print(f"Auto-selected only available port: {port} ({ports[0].description})")
        return port

    print("Available serial ports:")
    for idx, p in enumerate(ports, start=1):
        print(f"  [{idx}] {p.device} - {p.description}")

    while True:
        choice = input(f"Select port [1-{len(ports)}]: ").strip()
        if choice.isdigit() and 1 <= int(choice) <= len(ports):
            return ports[int(choice) - 1].device
        print("Invalid selection. Enter a number from the list.")


def format_timestamp(raw_ts: str, keep_esp_timestamp: bool, is_dump_row: bool) -> str:
    """Format timestamp for live vs. offline-dumped rows."""
    if keep_esp_timestamp:
        return raw_ts

    if is_dump_row:
        try:
            uptime_ms = int(float(raw_ts))
            return (
                datetime(1970, 1, 1, tzinfo=timezone.utc)
                + timedelta(milliseconds=uptime_ms)
            ).isoformat(timespec="milliseconds")
        except ValueError:
            pass

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_csv_row(
    line: str,
    keep_esp_timestamp: bool,
    is_dump_row: bool = False,
    label_override: str | None = None,
) -> list[str] | None:
    """Validate an incoming CSV line from the ESP32 and format it for output."""
    parts = [part.strip() for part in line.split(",")]
    if len(parts) != len(CSV_HEADER):
        return None

    # Skip the header line emitted by the ESP32
    if parts[0].lower() == "timestamp" and parts[1].lower() == "trial_id":
        return None

    raw_ts, trial_id, temp_s, hum_s, soil_s, light_s, label = parts
    if label_override is not None:
        label = label_override

    if not trial_id or label not in VALID_LABELS:
        print(f"[WARN] Skipping row with invalid trial_id or label: {line}")
        return None

    try:
        float(temp_s)
        float(hum_s)
        int(float(soil_s))
        int(float(light_s))
    except ValueError:
        print(f"[WARN] Skipping malformed numeric row: {line}")
        return None

    timestamp = format_timestamp(
        raw_ts, keep_esp_timestamp=keep_esp_timestamp, is_dump_row=is_dump_row
    )
    return [timestamp, trial_id, temp_s, hum_s, soil_s, light_s, label]


def command_input_loop(
    cmd_queue: queue.Queue[str], stop_event: threading.Event
) -> None:
    """Queue terminal commands to be sent to the ESP32 on the serial thread."""
    while not stop_event.is_set():
        try:
            cmd = sys.stdin.readline()
        except OSError:
            break
        if not cmd:
            break
        cmd_clean = cmd.strip()
        if not cmd_clean:
            continue
        if cmd_clean.lower() in {"quit", "exit"}:
            stop_event.set()
            break
        cmd_queue.put(cmd_clean)


def run_logger(
    port: str,
    baud: int,
    output_path: Path,
    overwrite: bool,
    keep_esp_timestamp: bool,
    dump_only: bool,
    clear_after_dump: bool,
    label_override: str | None = None,
) -> int:
    """Connect to the ESP32 serial port, log live or dump flash data to CSV."""
    if label_override is not None and label_override not in VALID_LABELS:
        raise SystemExit(
            f"Invalid --label {label_override!r}. Allowed: {', '.join(sorted(VALID_LABELS))}"
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    mode = "w" if overwrite else "a"
    write_header = overwrite or not output_path.exists() or output_path.stat().st_size == 0

    print(f"Connecting to {port} at {baud} baud...")
    print(f"Saving CSV to: {output_path}")
    if label_override is not None:
        print(f"Python label override active: {label_override}")
    if dump_only:
        print("Mode: OFFLINE FLASH DUMP (will request LittleFS log and exit)\n")
    else:
        print(
            "Mode: LIVE LOGGING (starts PAUSED - nothing is written to CSV until you type START)\n"
            "Set trial/label first (e.g., TRIAL:3, label:Test, label:Overwatered, STATUS), then type START to log.\n"
            "Type PAUSE to pause again, or 'quit' / Ctrl+C to stop.\n"
        )

    rows_saved = 0
    in_dump = False
    logging_active = dump_only
    stop_event = threading.Event()
    cmd_queue: queue.Queue[str] = queue.Queue()
    csv_file = None
    writer = None

    def ensure_csv_writer() -> csv.writer:
        nonlocal csv_file, writer
        if writer is None:
            csv_file = output_path.open(mode, newline="", encoding="utf-8")
            writer = csv.writer(csv_file)
            if write_header:
                writer.writerow(CSV_HEADER)
                csv_file.flush()
        return writer

    with serial.Serial(port, baudrate=baud, timeout=0.25, write_timeout=1.0) as ser:
        # Allow ESP32 to finish booting if opening Serial triggers a reset
        time.sleep(2.2)

        if dump_only:
            ser.reset_input_buffer()
            ser.write(b"PAUSE\n")
            ser.flush()
            time.sleep(0.2)
            ser.write(b"DUMP\n")
            ser.flush()
        else:
            input_thread = threading.Thread(
                target=command_input_loop,
                args=(cmd_queue, stop_event),
                daemon=True,
            )
            input_thread.start()
            try:
                ser.write(b"PAUSE\n")
                ser.flush()
            except serial.SerialException as exc:
                print(f"[WARN] Could not send initial PAUSE to ESP32: {exc}")
            print("[READY] Type a command (TRIAL:..., label:..., STATUS, START) and press Enter:")

        dump_idle_polls = 0
        try:
            while not stop_event.is_set():
                while not cmd_queue.empty():
                    cmd_clean = cmd_queue.get_nowait()
                    cmd_lower = cmd_clean.lower()
                    if cmd_lower == "start":
                        logging_active = True
                        print("[INFO] Logging started; saving incoming rows to CSV.")
                    elif cmd_lower == "pause":
                        logging_active = False
                        print("[INFO] Logging paused; ignoring incoming rows.")
                    elif cmd_lower.startswith("label:"):
                        requested_label = cmd_clean.split(":", 1)[1].strip()
                        if requested_label == "Overwatered":
                            label_override = "Overwatered"
                            print("[INFO] Python label override -> Overwatered (no ESP32 reflash needed).")
                            continue
                        if requested_label in VALID_LABELS:
                            label_override = None
                    try:
                        ser.write((cmd_clean + "\n").encode("utf-8"))
                        ser.flush()
                    except serial.SerialException as exc:
                        print(f"[ERROR] Failed to send command to ESP32: {exc}")
                        stop_event.set()
                        break

                if stop_event.is_set():
                    break

                raw_bytes = ser.readline()
                if not raw_bytes:
                    if dump_only:
                        dump_idle_polls += 1
                        if dump_idle_polls >= 40:
                            print("[WARN] Timed out waiting for # DUMP_END.")
                            break
                    continue

                dump_idle_polls = 0
                line = raw_bytes.decode("utf-8", errors="replace").strip()
                if not line:
                    continue

                if line == "# DUMP_BEGIN":
                    in_dump = True
                    print(line)
                    continue

                if line == "# DUMP_END":
                    in_dump = False
                    print(line)
                    if dump_only:
                        if clear_after_dump:
                            ser.write(b"CLEAR\n")
                            ser.flush()
                            time.sleep(0.3)
                            ack = ser.readline().decode("utf-8", errors="replace").strip()
                            if ack:
                                print(ack)
                        break
                    continue

                if line.startswith("#"):
                    print(line)
                    continue

                # In --dump mode, only save rows inside DUMP_BEGIN..DUMP_END
                if dump_only and not in_dump:
                    continue

                # In live mode, ignore rows until the user types START (unless dumping)
                if not dump_only and not logging_active and not in_dump:
                    continue

                row = parse_csv_row(
                    line,
                    keep_esp_timestamp=keep_esp_timestamp,
                    is_dump_row=in_dump,
                    label_override=label_override,
                )
                if row is None:
                    continue

                active_writer = ensure_csv_writer()
                active_writer.writerow(row)
                csv_file.flush()
                rows_saved += 1
                print(f"[{rows_saved}] {','.join(row)}")
        except KeyboardInterrupt:
            print("\nStopping logger...")
        finally:
            stop_event.set()
            if csv_file is not None:
                csv_file.close()

    print(f"Done. Total rows saved in this session: {rows_saved}")
    return rows_saved


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Log ESP32 GreenhouseGuard serial output or dump offline LittleFS logs to CSV."
    )
    parser.add_argument(
        "--port",
        help="Serial port (e.g., COM3 on Windows or /dev/ttyUSB0 on Linux/macOS).",
    )
    parser.add_argument(
        "--baud",
        type=int,
        default=115200,
        help="Serial baud rate (default: 115200).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"Output CSV path (default: {DEFAULT_OUTPUT}).",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite the output CSV instead of appending.",
    )
    parser.add_argument(
        "--keep-esp-timestamp",
        action="store_true",
        help="Keep raw ESP32 millis() instead of formatting ISO-8601 timestamps.",
    )
    parser.add_argument(
        "--dump",
        action="store_true",
        help="Dump saved offline LittleFS rows from the ESP32 to CSV and exit.",
    )
    parser.add_argument(
        "--clear-after-dump",
        action="store_true",
        help="Clear the ESP32 LittleFS /log.csv after a successful --dump.",
    )
    parser.add_argument(
        "--label",
        help="Override the label written to CSV in Python without reflashing ESP32.",
    )

    args = parser.parse_args()
    port = select_serial_port(args.port)
    run_logger(
        port=port,
        baud=args.baud,
        output_path=args.output,
        overwrite=args.overwrite,
        keep_esp_timestamp=args.keep_esp_timestamp,
        dump_only=args.dump,
        clear_after_dump=args.clear_after_dump,
        label_override=args.label,
    )


if __name__ == "__main__":
    main()
