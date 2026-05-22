# Dust Accumulation Early Warning System

Predictive maintenance for computers — detects dust buildup and degraded cooling *before* thermal damage occurs, using a NodeMCU ESP8266 + GP2Y1010AU0F optical sensor and real-time CPU monitoring.

---

## The Problem

Dust is the leading cause of silent hardware failure in PCs. It insulates heatsinks, reduces airflow, and causes CPUs to throttle or fail — often with no visible warning. Standard temperature alerts fire only *after* damage begins. This system catches the problem weeks earlier by combining two independent signals: airborne particle density and CPU thermal efficiency.

---

## How It Works

```
[NodeMCU ESP8266]
[GP2Y1010AU0F sensor]
        │  PM2.5 reading over USB serial (PM25:<value>\n)
        ▼
[Python Monitor — cooling_monitor.py]
    1. Learns your CPU's idle baseline temperature (adaptive, 5-min window)
    2. Tracks cumulative dust exposure integral (µg·h/m³) over time
    3. Monitors CPU temp ÷ load ratio as a cooling efficiency metric
    4. Combines all three signals → status: OK / WARN / CLEAN_SOON / CLEAN_NOW
        │
        ▼
   [CSV log → analysis / alerting]
```

### Status Levels

| Status | Meaning |
|---|---|
| `OK__DUST_LOW__NO_ACTION` | Healthy — no action needed |
| `WARN_COOLING__DUST_MEDIUM__CLEAN_SOON` | Schedule cleaning within a week |
| `BAD_COOLING__DUST_HIGH__CLEAN_NOW` | Clean immediately — thermal risk |

---

## Hardware

| Component | Part | Notes |
|---|---|---|
| Microcontroller | NodeMCU ESP8266 (ESP-12E) | 3.3 V logic, built-in USB serial |
| Dust sensor | Sharp GP2Y1010AU0F | Optical PM2.5, analog output |
| Resistor | 150 Ω | LED current limit |
| Capacitor | 220 µF | Stabilise sensor Vcc rail |

### Wiring

```
GP2Y1010AU0F          NodeMCU ESP8266
──────────────────────────────────────────
Pin 1 (V-LED)  ──[150Ω]──  D1 (GPIO 5)
Pin 2 (GND)    ─────────── GND
Pin 3 (LED-GND)─────────── GND
Pin 4 (S-GND)  ─────────── GND
Pin 5 (Vo)     ─────────── A0
Pin 6 (Vcc)    ─────────── 3.3 V
[220 µF cap across 3.3V–GND, placed close to sensor pins]
```

> NodeMCU runs on **3.3 V**, not 5 V. Connecting the sensor Vcc to the VIN (5 V) pin damages the ESP8266's ADC.

---

## Software Setup

### Requirements

- Windows 10/11
- [OpenHardwareMonitor](https://openhardwaremonitor.org/) running **as Administrator**
- Python 3.10+
- Arduino IDE (to flash `hardware/dust_sensor.ino`)

### Install

```bash
git clone https://github.com/YOUR_USERNAME/dust-cooling-monitor.git
cd dust-cooling-monitor
pip install -r requirements.txt
```

### Flash the NodeMCU

1. Open `hardware/dust_sensor.ino` in Arduino IDE
2. Board: **NodeMCU 1.0 (ESP-12E Module)**
3. Upload speed: 115200
4. Flash → open Serial Monitor at 9600 baud to verify output: `PM25:34.72`

### Run — Real Hardware

```bash
# Auto-detect NodeMCU port
python src/cooling_monitor.py

# Or specify port manually
python src/cooling_monitor.py --port COM4          # Windows
python src/cooling_monitor.py --port /dev/ttyUSB0  # Linux
```

### Run — Simulation Mode (no hardware needed)

```bash
python src/cooling_monitor.py --simulate
```

---

## Sample Output

```
Phase 1: Learning idle baseline for 5 minutes...
────────────────────────────────────────────────────────────────────────────
[2025-01-10T14:22:01] (Baseline) Temp=38.0°C  Load=6.2%  PM2.5=41.3µg/m³
[2025-01-10T14:22:06] (Baseline) Temp=37.5°C  Load=4.8%  PM2.5=38.7µg/m³
...
────────────────────────────────────────────────────────────────────────────
Baseline locked: 38.1°C (from 42 idle samples)
Phase 2: Active monitoring.
────────────────────────────────────────────────────────────────────────────
[2025-01-10T14:27:10] Temp=52.0°C  Load=67.4%  ΔT=+13.9°C  PM2.5=44.3µg/m³  Dust=98234µg·h/m³  Ratio=0.77  [WARN_COOLING__DUST_MEDIUM__CLEAN_SOON]
```

---

## Project Structure

```
dust-cooling-monitor/
├── src/
│   └── cooling_monitor.py     # main monitoring script (Python)
├── hardware/
│   └── dust_sensor.ino        # NodeMCU ESP8266 firmware
├── docs/
│   └── architecture.md        # signal pipeline and design rationale
├── logs/                      # CSV output (gitignored)
├── requirements.txt
├── .gitignore
└── README.md
```

---

## Key Engineering Decisions

**Why NodeMCU instead of Arduino?**
NodeMCU's ESP8266 has WiFi built in, opening a path to MQTT telemetry or a web dashboard without extra hardware. The 3.3 V ADC also better matches the GP2Y1010's output range than a 5 V Arduino (which requires a voltage divider on Vo).

**Why cumulative dust exposure (∫ PM2.5 dt)?**
An instantaneous spike (window open, someone walking past) doesn't cause buildup. What matters is the total particle mass the intake has ingested over weeks — the time-integral of concentration. This mirrors how radiation dose (mSv) differs from dose rate (mSv/hr).

**Why a temp/load ratio?**
Absolute temperature varies by CPU model, workload, and ambient room temperature. `cpu_temp ÷ cpu_load_percent` normalises this: if the ratio drifts upward over weeks at comparable workloads, cooling efficiency is degrading — the early signal before any threshold is breached.

**Why an adaptive baseline?**
Hard-coding "warn at 70°C" fails on cool mini-ITX builds and misses degradation on older machines. Measuring idle temperature on first run makes every threshold relative to *this specific PC in this specific environment*.

---

## Future Work

- [ ] Serial port auto-detection improvement (VID/PID matching)
- [ ] MQTT publish over WiFi
- [ ] Tkinter or Flask dashboard for live visualisation
- [ ] Desktop/email alert when status hits `CLEAN_NOW`
- [ ] Persist cumulative dust across reboots (write to file on exit)
- [ ] Raspberry Pi port (remove WMI dependency, use `psutil`)

---

## License

MIT