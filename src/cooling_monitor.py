"""
Dust Accumulation Early Warning System
---------------------------------------
Monitors CPU temperature, load, and PM2.5 dust levels to predict
when a computer needs cleaning before thermal damage occurs.

Hardware : NodeMCU ESP8266 + GP2Y1010AU0F dust sensor
Software : OpenHardwareMonitor (must be running as Administrator)

Usage:
    python cooling_monitor.py                        # real hardware (auto-detect port)
    python cooling_monitor.py --port COM4            # specify serial port manually
    python cooling_monitor.py --simulate             # no hardware needed
"""

import time
import csv
import os
import sys
import random
import argparse
from datetime import datetime

import pandas as pd

# WMI — Windows only, required for real CPU sensor reads
try:
    import wmi
    WMI_AVAILABLE = True
except ImportError:
    WMI_AVAILABLE = False

# pyserial — required for NodeMCU communication
try:
    import serial
    import serial.tools.list_ports
    SERIAL_AVAILABLE = True
except ImportError:
    SERIAL_AVAILABLE = False


# ── CONFIG ────────────────────────────────────────────────────────────────────

LOG_DIR              = "logs"
LOG_FILE             = os.path.join(LOG_DIR, "cooling_log.csv")
SAMPLE_INTERVAL_SEC  = 5
BASELINE_DURATION_SEC = 300          # 5 minutes of idle learning
LOW_LOAD_MAX         = 20.0          # % CPU load considered idle

NODEMCU_BAUD         = 9600
SERIAL_TIMEOUT_SEC   = 2

# Temperature thresholds (above idle baseline)
WARN_DELTA = 10.0                    # °C above baseline → warn
BAD_DELTA  = 15.0                    # °C above baseline → critical

# Cumulative dust exposure thresholds (µg·h/m³)
DUST_WARN_EXPOSURE = 1e5
DUST_BAD_EXPOSURE  = 2e5

# Temp/load ratio thresholds (°C per % CPU load)
RATIO_WARN_SOON   = 1.2
RATIO_WARN_STRONG = 1.3
RATIO_BAD_NOW     = 1.6


# ── SERIAL / NODEMCU ──────────────────────────────────────────────────────────

def find_nodemcu_port() -> str | None:
    """
    Auto-detect NodeMCU by scanning COM ports for CP210x or CH340 USB-serial
    chips (the two most common NodeMCU USB chips).
    """
    if not SERIAL_AVAILABLE:
        return None
    for port in serial.tools.list_ports.comports():
        desc = (port.description or "").lower()
        if any(chip in desc for chip in ["cp210", "ch340", "usb serial", "nodemcu"]):
            return port.device
    return None


def open_serial(port: str | None) -> "serial.Serial | None":
    """Open serial connection to NodeMCU. Returns None on failure."""
    if not SERIAL_AVAILABLE:
        print("[WARN] pyserial not installed — pip install pyserial")
        return None
    target = port or find_nodemcu_port()
    if target is None:
        print("[WARN] NodeMCU not found. Plug in USB or use --port COMx / /dev/ttyUSBx")
        return None
    try:
        ser = serial.Serial(target, NODEMCU_BAUD, timeout=SERIAL_TIMEOUT_SEC)
        time.sleep(2)  # let ESP8266 finish booting
        print(f"  NodeMCU connected on {target} @ {NODEMCU_BAUD} baud")
        return ser
    except serial.SerialException as e:
        print(f"[WARN] Could not open {target}: {e}")
        return None


def read_pm25_from_nodemcu(ser: "serial.Serial") -> float | None:
    """
    Read one PM2.5 value from NodeMCU serial stream.
    NodeMCU sends:  PM25:<value>\n
    Returns float µg/m³ or None on parse failure / timeout.
    """
    try:
        # Drain stale bytes, then wait for a fresh line
        ser.reset_input_buffer()
        deadline = time.time() + SERIAL_TIMEOUT_SEC
        while time.time() < deadline:
            raw = ser.readline().decode("utf-8", errors="ignore").strip()
            if raw.startswith("PM25:"):
                return float(raw.split(":")[1])
    except (serial.SerialException, ValueError, UnicodeDecodeError):
        pass
    return None


# ── SIMULATION FALLBACKS ──────────────────────────────────────────────────────

def simulate_cpu() -> tuple:
    load = random.uniform(5, 85)
    temp = 35 + (load * 0.55) + random.uniform(-2, 2)
    return round(temp, 1), round(load, 1)


def simulate_pm25() -> float:
    base  = 40.0
    noise = random.uniform(-10, 10)
    spike = random.uniform(30, 80) if random.random() < 0.05 else 0.0
    return max(0.0, base + noise + spike)


# ── WMI CPU SENSOR ────────────────────────────────────────────────────────────

def read_cpu_temp_and_load(c) -> tuple:
    """Read CPU temp and load from OpenHardwareMonitor via WMI."""
    cpu_temp = None
    cpu_load = None
    try:
        for s in c.Sensor():
            if s.SensorType == "Temperature" and "CPU" in s.Name and cpu_temp is None:
                cpu_temp = float(s.Value)
            elif s.SensorType == "Load" and s.Name == "CPU Total":
                cpu_load = float(s.Value)
    except Exception as e:
        print(f"  [WMI ERROR] {e}")
    return cpu_temp, cpu_load


# ── LOGGING ───────────────────────────────────────────────────────────────────

def init_log_file(path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if not os.path.exists(path):
        with open(path, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow([
                "timestamp", "cpu_temp_c", "cpu_load_percent",
                "phase", "baseline_idle_temp_c", "delta_temp_c",
                "pm25_ug_m3", "cumulative_dust_ug_h_m3",
                "temp_load_ratio_c_per_pct", "status",
            ])


def append_log(path: str, row: list) -> None:
    with open(path, "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow(row)


# ── STATUS ENGINE ─────────────────────────────────────────────────────────────

def compute_status(delta_temp: float, cumulative_dust: float,
                   temp_load_ratio: float | None) -> str:
    if delta_temp < WARN_DELTA:
        cooling = "OK"
    elif delta_temp < BAD_DELTA:
        cooling = "WARN_COOLING"
    else:
        cooling = "BAD_COOLING"

    if cumulative_dust < DUST_WARN_EXPOSURE:
        dust = "DUST_LOW"
    elif cumulative_dust < DUST_BAD_EXPOSURE:
        dust = "DUST_MEDIUM"
    else:
        dust = "DUST_HIGH"

    clean = "NO_ACTION"
    if temp_load_ratio is not None:
        if (
            (dust == "DUST_MEDIUM" and temp_load_ratio > RATIO_WARN_SOON)
            or (dust == "DUST_HIGH"   and temp_load_ratio > 1.0)
            or (cooling == "WARN_COOLING" and temp_load_ratio > RATIO_WARN_STRONG)
        ):
            clean = "CLEAN_SOON"
        if (
            (dust == "DUST_HIGH" and cooling == "BAD_COOLING")
            or (temp_load_ratio > RATIO_BAD_NOW and delta_temp > BAD_DELTA)
        ):
            clean = "CLEAN_NOW"

    return f"{cooling}__{dust}__{clean}"


# ── MAIN ──────────────────────────────────────────────────────────────────────

def main(simulate: bool = False, port: str | None = None) -> None:

    # ── Set up CPU sensor ────────────────────────────────────────────────────
    wmi_client = None
    if not simulate:
        if not WMI_AVAILABLE:
            print("[ERROR] wmi package not found. Use --simulate or: pip install wmi")
            sys.exit(1)
        print("Connecting to OpenHardwareMonitor WMI...")
        wmi_client = wmi.WMI(namespace="root\\OpenHardwareMonitor")
        print("  WMI connected. Ensure OpenHardwareMonitor.exe is running as Administrator.")

    # ── Set up NodeMCU serial ────────────────────────────────────────────────
    ser = None
    if not simulate:
        print("Looking for NodeMCU ESP8266...")
        ser = open_serial(port)
        if ser is None:
            print("  NodeMCU not found — falling back to PM2.5 simulation.")

    if simulate:
        print("Running in SIMULATION mode — no hardware required.\n")

    init_log_file(LOG_FILE)

    baseline_samples: list = []
    baseline_idle_temp     = None
    start_time             = time.time()
    last_sample_time       = time.time()
    cumulative_dust        = 0.0

    print(f"\nPhase 1: Learning idle baseline for {BASELINE_DURATION_SEC // 60} minutes...")
    print("─" * 76)

    try:
        while True:
            now = datetime.now().isoformat(timespec="seconds")

            # ── CPU readings ─────────────────────────────────────────────────
            if simulate:
                cpu_temp, cpu_load = simulate_cpu()
            else:
                cpu_temp, cpu_load = read_cpu_temp_and_load(wmi_client)

            if cpu_temp is None or cpu_load is None:
                print(f"[{now}] Sensor read failed — is OpenHardwareMonitor running as admin?")
                time.sleep(SAMPLE_INTERVAL_SEC)
                continue

            # ── PM2.5 reading from NodeMCU (or simulation) ───────────────────
            if simulate or ser is None:
                pm25 = simulate_pm25()
            else:
                pm25 = read_pm25_from_nodemcu(ser)
                if pm25 is None:
                    print(f"[{now}] NodeMCU read timeout — skipping sample.")
                    time.sleep(SAMPLE_INTERVAL_SEC)
                    continue

            # ── Integrate dust exposure ───────────────────────────────────────
            current_time     = time.time()
            dt_hours         = (current_time - last_sample_time) / 3600.0
            last_sample_time = current_time
            cumulative_dust += pm25 * dt_hours

            elapsed = current_time - start_time

            # Per-iteration defaults
            delta_temp      = None
            temp_load_ratio = None

            if elapsed <= BASELINE_DURATION_SEC:
                # ── Baseline learning phase ───────────────────────────────────
                phase  = "baseline_learning"
                status = "LEARNING_BASELINE"
                if cpu_load <= LOW_LOAD_MAX:
                    baseline_samples.append(cpu_temp)
                print(
                    f"[{now}] (Baseline) Temp={cpu_temp:.1f}°C  "
                    f"Load={cpu_load:.1f}%  PM2.5={pm25:.1f}µg/m³"
                )

            else:
                # ── Monitoring phase ──────────────────────────────────────────
                if baseline_idle_temp is None:
                    baseline_idle_temp = (
                        float(pd.Series(baseline_samples).mean())
                        if baseline_samples else cpu_temp
                    )
                    print("\n" + "─" * 76)
                    print(f"Baseline locked: {baseline_idle_temp:.1f}°C "
                          f"(from {len(baseline_samples)} idle samples)")
                    print("Phase 2: Active monitoring.\n" + "─" * 76)

                phase       = "monitoring"
                delta_temp  = cpu_temp - baseline_idle_temp
                if cpu_load > 5.0:
                    temp_load_ratio = cpu_temp / cpu_load

                status    = compute_status(delta_temp, cumulative_dust, temp_load_ratio)
                ratio_str = f"{temp_load_ratio:.2f}" if temp_load_ratio is not None else "N/A"

                print(
                    f"[{now}] Temp={cpu_temp:.1f}°C  Load={cpu_load:.1f}%  "
                    f"ΔT={delta_temp:+.1f}°C  PM2.5={pm25:.1f}µg/m³  "
                    f"Dust={cumulative_dust:.0f}µg·h/m³  Ratio={ratio_str}  [{status}]"
                )

            append_log(LOG_FILE, [
                now, f"{cpu_temp:.2f}", f"{cpu_load:.2f}",
                phase,
                "" if baseline_idle_temp is None else f"{baseline_idle_temp:.2f}",
                "" if delta_temp is None else f"{delta_temp:.2f}",
                f"{pm25:.2f}", f"{cumulative_dust:.2f}",
                "" if temp_load_ratio is None else f"{temp_load_ratio:.3f}",
                status,
            ])

            time.sleep(SAMPLE_INTERVAL_SEC)

    except KeyboardInterrupt:
        print(f"\n\nStopped. Log saved → {LOG_FILE}")
        if ser:
            ser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Dust Accumulation Early Warning System")
    parser.add_argument("--simulate", action="store_true",
                        help="Simulate all sensors — no hardware or OHM needed")
    parser.add_argument("--port", type=str, default=None,
                        help="NodeMCU serial port (e.g. COM4 or /dev/ttyUSB0). "
                             "Auto-detected if not specified.")
    args = parser.parse_args()
    main(simulate=args.simulate, port=args.port)
