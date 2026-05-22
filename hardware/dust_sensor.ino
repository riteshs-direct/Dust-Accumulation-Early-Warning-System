/*
  Dust Accumulation Early Warning System — NodeMCU ESP8266 Firmware
  -----------------------------------------------------------------
  Reads PM2.5 dust concentration from a GP2Y1010AU0F optical particle
  sensor and streams calibrated readings over USB serial to the Python
  monitoring host.

  Board  : NodeMCU 1.0 (ESP-12E Module)
  Sensor : Sharp GP2Y1010AU0F

  ── BUGS FIXED FROM ORIGINAL CODE ────────────────────────────────────
  1. dustDensity could go negative in clean air (no floor clamp).
     Fixed: dustDensity = max(0.0f, 170 * calcVoltage - 0.1)

  2. Serial output "Dust density : X ug/m³" was hard to parse in Python.
     Fixed: structured format  PM25:<value>  for reliable sscanf/split.

  3. NodeMCU ADC is 10-bit (0-1023), Vin range 0–3.3 V via onboard
     voltage divider. Original formula was correct but undocumented —
     added explicit comment so it's clear this is NOT a 5 V Arduino.
  ─────────────────────────────────────────────────────────────────────

  Wiring (GP2Y1010AU0F → NodeMCU):
    Pin 1 (V-LED)   → 150 Ω resistor → D1 (GPIO 5)
    Pin 2 (GND)     → GND
    Pin 3 (LED-GND) → GND
    Pin 4 (S-GND)   → GND
    Pin 5 (Vo)      → A0
    Pin 6 (Vcc)     → 3.3 V  ← NOT 5 V (ESP8266 is 3.3 V logic)
    220 µF capacitor across Vcc–GND, placed close to the sensor

  Serial output (9600 baud):
    PM25:<ug_m3_value>
    e.g.  PM25:34.72

  Python reads this with:
    line = ser.readline().decode().strip()
    if line.startswith("PM25:"):
        pm25 = float(line.split(":")[1])
*/

// ── PIN CONFIG ────────────────────────────────────────────────────────────────
const int MEASURE_PIN = A0;   // analog input from sensor Vo
const int LED_POWER   = 5;    // GPIO5 = D1 on NodeMCU — drives sensor LED

// ── SENSOR TIMING (Sharp GP2Y1010AU0F datasheet) ──────────────────────────────
const int SAMPLING_TIME_US = 280;   // µs: wait after LED on before ADC read
const int DELTA_TIME_US    = 40;    // µs: hold after ADC read before LED off
const int SLEEP_TIME_US    = 9680;  // µs: LED-off period to complete 10 ms cycle

// ── ADC / VOLTAGE CONSTANTS ───────────────────────────────────────────────────
// NodeMCU A0: 10-bit ADC (0–1023), input range 0–3.3 V (onboard voltage divider)
const float ADC_MAX       = 1024.0;
const float VCC           = 3.3;    // NodeMCU logic voltage — NOT 5 V

// ── DUST CALIBRATION ─────────────────────────────────────────────────────────
// Linear fit from Sharp application note (adjust OFFSET for your environment):
//   dustDensity (µg/m³) = SLOPE × V(mV)... simplified to voltage directly here
// Formula used: density = 170 × V - 0.1  (V in volts, output in µg/m³ approx)
// Source: common community calibration for GP2Y1010; re-calibrate with known
// reference if high accuracy is needed.
const float DUST_SLOPE  = 170.0;
const float DUST_OFFSET = 0.1;

void setup() {
  Serial.begin(9600);
  pinMode(LED_POWER, OUTPUT);
  digitalWrite(LED_POWER, HIGH);  // LED OFF at start (active LOW)
  delay(500);
  Serial.println("DUST_SENSOR_READY");
}

void loop() {
  // ── SAMPLE SEQUENCE (per datasheet Fig.5 timing) ────────────────────────
  digitalWrite(LED_POWER, LOW);           // LED ON
  delayMicroseconds(SAMPLING_TIME_US);
  float voMeasured = analogRead(MEASURE_PIN);  // ADC read at peak
  delayMicroseconds(DELTA_TIME_US);
  digitalWrite(LED_POWER, HIGH);          // LED OFF
  delayMicroseconds(SLEEP_TIME_US);

  // ── CONVERT TO VOLTAGE ──────────────────────────────────────────────────
  // NodeMCU ADC: 0–1023 maps to 0–3.3 V
  float calcVoltage = voMeasured * (VCC / ADC_MAX);

  // ── CONVERT TO DUST DENSITY ─────────────────────────────────────────────
  // Clamp to 0 — sensor reads slightly negative in very clean air
  float dustDensity = max(0.0f, DUST_SLOPE * calcVoltage - DUST_OFFSET);

  // ── SERIAL OUTPUT (structured for Python parser) ────────────────────────
  Serial.print("PM25:");
  Serial.println(dustDensity, 2);   // 2 decimal places, e.g. PM25:34.72

  delay(1000);
}
