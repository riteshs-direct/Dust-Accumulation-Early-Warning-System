# System Architecture

## Signal Pipeline

```
Physical World
     │
     ├─ Airborne dust particles
     │        │
     │   [GP2Y1010AU0F]          Optical scattering sensor
     │   Infrared LED + photodiode
     │   Output: analog voltage (0–3.5V)
     │        │
     │   [Arduino Uno]           ADC conversion + calibration
     │   10-bit ADC @ 5V ref
     │   Timing: 280µs LED pulse (per datasheet)
     │   Output: PM2.5 µg/m³ over USB serial @ 9600 baud
     │        │
     └─────────────────────────────────┐
                                       │
CPU Hardware                           │
     │                                 │
     ├─ CPU die temperature             │
     ├─ CPU load %                      │
     │        │                         │
     │   [OpenHardwareMonitor]          │
     │   WMI namespace bridge           │
     │        │                         │
     └────────┴─────────────────────────▼
                              [cooling_monitor.py]
                                       │
                              ┌────────┴────────┐
                              │   Phase 1       │
                              │ Baseline learn  │ (first 5 min, idle samples)
                              └────────┬────────┘
                                       │ baseline_idle_temp locked
                              ┌────────┴────────┐
                              │   Phase 2       │
                              │  Monitoring     │
                              │                 │
                              │ delta_temp      │ = cpu_temp - baseline
                              │ cumul_dust      │ = ∫ pm25 dt (µg·h/m³)
                              │ temp_load_ratio │ = cpu_temp / cpu_load
                              └────────┬────────┘
                                       │
                              ┌────────┴────────┐
                              │  Status Engine  │
                              │                 │
                              │ cooling_status  │ OK / WARN / BAD
                              │ dust_status     │ LOW / MEDIUM / HIGH
                              │ clean_flag      │ NO_ACTION / SOON / NOW
                              └────────┬────────┘
                                       │
                                  [CSV log]
```

## Why Cumulative Exposure (∫ PM2.5 dt)?

Instantaneous PM2.5 spikes (opening a window, someone cooking nearby)
don't cause dust buildup. What matters is the *total mass of particles*
the machine has ingested over time — which is the time-integral of
concentration. This is the same principle as radiation dose (mSv) vs
dose rate (mSv/hr).

## Threshold Rationale

| Threshold | Value | Basis |
|---|---|---|
| WARN_DELTA | 10°C above idle | Typical safe headroom before throttling |
| BAD_DELTA | 15°C above idle | Throttling likely on most consumer CPUs |
| DUST_WARN | 1e5 µg·h/m³ | Empirical — ~weeks in an average office |
| DUST_BAD | 2e5 µg·h/m³ | Empirical — cleaning strongly overdue |
| RATIO_WARN | 1.2 °C/% | Noticeably degraded cooling efficiency |
| RATIO_BAD | 1.6 °C/% | Severely degraded — thermal risk |

All thresholds should be re-calibrated per environment. The `--simulate`
mode is designed to let you test threshold sensitivity without hardware.
