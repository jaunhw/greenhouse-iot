/*
 * GreenhouseGuard - ESP32 Data Collection Firmware (Online + Offline LittleFS)
 *
 * Collects temperature, humidity, soil moisture (ADC), and light (ADC)
 * readings using the configured ESP32 extender pinout.
 *
 * Dual-mode logging:
 *   1. Streams CSV rows over USB Serial (115200 baud) when connected to a PC.
 *   2. Appends CSV rows to internal LittleFS flash (/log.csv) so you can run
 *      untethered on a battery/power bank and dump the data later.
 *
 * Persists trial_id and label in NVS (Preferences) across reboots so you can
 * configure them over USB before unplugging for an outdoor/offline run.
 *
 * Required Arduino Libraries:
 *   - DHT sensor library (by Adafruit)
 *   - Adafruit Unified Sensor
 *   (LittleFS and Preferences are built into the ESP32 Arduino core.)
 *
 * Serial Monitor / serial_logger.py Commands (newline-terminated):
 *   TRIAL:<id>       Set & save trial_id (e.g., TRIAL:trial_01)
 *   LABEL:<name>     Set & save label (Optimal, Heat_Stress, Water_Stress, Low_Light, Multiple_Stress)
 *   INTERVAL:<ms>    Set sampling interval in ms (minimum 2000 for DHT11/DHT22)
 *   DUMP             Stream all saved rows from LittleFS flash over Serial
 *   CLEAR            Delete saved /log.csv from LittleFS flash
 *   START            Resume logging
 *   PAUSE            Pause logging
 *   STATUS           Print current configuration and flash usage
 */

#include <Arduino.h>
#include <DHT.h>
#include <FS.h>
#include <LittleFS.h>
#include <Preferences.h>

// -------------------- Pin Definitions --------------------
#define DHT_PIN         4
#define SOIL_PIN        34   // ADC1 (Wi-Fi safe, input-only)
#define LDR_PIN         35   // ADC1 (Wi-Fi safe, input-only)

#define SERVO_PIN       18   // Kept idle during passive data collection
#define PUMP_PIN        23   // Kept OFF (LOW) for safety during data collection

#define BUZZER_PIN      19
#define LED_GREEN_PIN   25
#define LED_YELLOW_PIN  26
#define LED_RED_PIN     27

// -------------------- Sensor & Storage Config ------------
// Change DHT22 to DHT11 if you are using a DHT11 sensor.
#define DHT_TYPE        DHT11
#define ADC_SAMPLES     10     // Averaged samples per analog reading to reduce noise
#define SERIAL_BAUD     115200
#define LOG_FILE_PATH   "/log.csv"
#define MIN_FREE_BYTES  4096   // Keep 4 KB safety margin in LittleFS

DHT dht(DHT_PIN, DHT_TYPE);
Preferences prefs;

// -------------------- Runtime State ----------------------
String currentTrialId = "trial_01";
String currentLabel   = "Optimal";
unsigned long sampleIntervalMs = 2000;
unsigned long lastSampleTimeMs = 0;
bool loggingEnabled = true;
bool littleFsReady  = false;

// -------------------- Helper Functions -------------------
int readAveragedADC(int pin, int samples) {
  long sum = 0;
  for (int i = 0; i < samples; i++) {
    sum += analogRead(pin);
    delay(5);
  }
  return static_cast<int>(sum / samples);
}

void setStatusLEDs(bool green, bool yellow, bool red) {
  digitalWrite(LED_GREEN_PIN, green ? HIGH : LOW);
  digitalWrite(LED_YELLOW_PIN, yellow ? HIGH : LOW);
  digitalWrite(LED_RED_PIN, red ? HIGH : LOW);
}

void beep(unsigned int durationMs) {
  digitalWrite(BUZZER_PIN, HIGH);
  delay(durationMs);
  digitalWrite(BUZZER_PIN, LOW);
}

bool isValidLabel(const String& label) {
  return label == "Optimal" ||
         label == "Heat_Stress" ||
         label == "Water_Stress" ||
         label == "Low_Light" ||
         label == "Multiple_Stress" ||
         label == "Test";
}

void appendRowToFlash(const String& csvRow) {
  if (!littleFsReady) {
    return;
  }

  size_t freeBytes = LittleFS.totalBytes() - LittleFS.usedBytes();
  if (freeBytes < MIN_FREE_BYTES) {
    Serial.println(F("# WARN: LittleFS flash nearly full; skipping flash write. Run DUMP then CLEAR."));
    return;
  }

  File file = LittleFS.open(LOG_FILE_PATH, FILE_APPEND);
  if (!file) {
    Serial.println(F("# ERROR: Failed to open /log.csv for append."));
    return;
  }
  file.println(csvRow);
  file.close();
}

void dumpFlashLog() {
  if (!littleFsReady) {
    Serial.println(F("# ERROR: LittleFS not mounted."));
    return;
  }

  if (!LittleFS.exists(LOG_FILE_PATH)) {
    Serial.println(F("# DUMP_BEGIN"));
    Serial.println(F("# No offline log file found (/log.csv is empty)."));
    Serial.println(F("# DUMP_END"));
    return;
  }

  File file = LittleFS.open(LOG_FILE_PATH, FILE_READ);
  if (!file) {
    Serial.println(F("# ERROR: Failed to open /log.csv for reading."));
    return;
  }

  Serial.println(F("# DUMP_BEGIN"));
  while (file.available()) {
    String line = file.readStringUntil('\n');
    line.trim();
    if (line.length() > 0) {
      Serial.println(line);
    }
  }
  file.close();
  Serial.println(F("# DUMP_END"));
}

void clearFlashLog() {
  if (!littleFsReady) {
    Serial.println(F("# ERROR: LittleFS not mounted."));
    return;
  }

  if (LittleFS.exists(LOG_FILE_PATH)) {
    LittleFS.remove(LOG_FILE_PATH);
  }
  Serial.println(F("# Flash log cleared (/log.csv removed)."));
  beep(50);
}

void printStatus() {
  Serial.println(F("# --- Data Collection Status ---"));
  Serial.print(F("# Logging: "));
  Serial.println(loggingEnabled ? F("RUNNING") : F("PAUSED"));
  Serial.print(F("# Trial ID: "));
  Serial.println(currentTrialId);
  Serial.print(F("# Label: "));
  Serial.println(currentLabel);
  Serial.print(F("# Interval (ms): "));
  Serial.println(sampleIntervalMs);

  if (littleFsReady) {
    size_t logSize = 0;
    if (LittleFS.exists(LOG_FILE_PATH)) {
      File f = LittleFS.open(LOG_FILE_PATH, FILE_READ);
      if (f) {
        logSize = f.size();
        f.close();
      }
    }
    Serial.print(F("# LittleFS Used / Total: "));
    Serial.print(LittleFS.usedBytes());
    Serial.print(F(" / "));
    Serial.print(LittleFS.totalBytes());
    Serial.print(F(" bytes (log.csv: "));
    Serial.print(logSize);
    Serial.println(F(" bytes)"));
  } else {
    Serial.println(F("# LittleFS: NOT AVAILABLE"));
  }
  Serial.println(F("# ------------------------------"));
}

void handleSerialCommand() {
  if (!Serial.available()) {
    return;
  }

  String cmd = Serial.readStringUntil('\n');
  cmd.trim();
  if (cmd.length() == 0) {
    return;
  }

  if (cmd.startsWith("TRIAL:")) {
    String val = cmd.substring(6);
    val.trim();
    if (val.length() > 0) {
      currentTrialId = val;
      prefs.putString("trial_id", currentTrialId);
      Serial.print(F("# Saved trial_id -> "));
      Serial.println(currentTrialId);
      beep(40);
    }
  } else if (cmd.substring(0, 6).equalsIgnoreCase("LABEL:")) {
    String val = cmd.substring(6);
    val.trim();
    if (isValidLabel(val)) {
      currentLabel = val;
      prefs.putString("label", currentLabel);
      Serial.print(F("# Saved label -> "));
      Serial.println(currentLabel);
      beep(40);
    } else {
      Serial.println(F("# Invalid label. Allowed: Optimal, Heat_Stress, Water_Stress, Low_Light, Multiple_Stress, Test"));
      beep(150);
    }
  } else if (cmd.startsWith("INTERVAL:")) {
    long val = cmd.substring(9).toInt();
    if (val >= 2000) {
      sampleIntervalMs = static_cast<unsigned long>(val);
      Serial.print(F("# Updated interval -> "));
      Serial.print(sampleIntervalMs);
      Serial.println(F(" ms"));
    } else {
      Serial.println(F("# Interval must be >= 2000 ms for DHT11/DHT22."));
    }
  } else if (cmd.equalsIgnoreCase("DUMP")) {
    dumpFlashLog();
  } else if (cmd.equalsIgnoreCase("CLEAR")) {
    clearFlashLog();
  } else if (cmd.equalsIgnoreCase("START")) {
    loggingEnabled = true;
    setStatusLEDs(false, false, false);
    Serial.println(F("# Logging RESUMED."));
    beep(40);
  } else if (cmd.equalsIgnoreCase("PAUSE")) {
    loggingEnabled = false;
    setStatusLEDs(false, true, false);
    Serial.println(F("# Logging PAUSED."));
    beep(80);
  } else if (cmd.equalsIgnoreCase("STATUS")) {
    printStatus();
  } else {
    Serial.print(F("# Unknown command: "));
    Serial.println(cmd);
  }
}

// -------------------- Setup & Loop -----------------------
void setup() {
  Serial.begin(SERIAL_BAUD);
  delay(500);

  // Ensure actuators stay safely off during data collection
  pinMode(PUMP_PIN, OUTPUT);
  digitalWrite(PUMP_PIN, LOW);

  pinMode(SERVO_PIN, OUTPUT);
  digitalWrite(SERVO_PIN, LOW);

  // Status LEDs & Buzzer
  pinMode(BUZZER_PIN, OUTPUT);
  pinMode(LED_GREEN_PIN, OUTPUT);
  pinMode(LED_YELLOW_PIN, OUTPUT);
  pinMode(LED_RED_PIN, OUTPUT);

  // Yellow LED on during initialization
  setStatusLEDs(false, true, false);

  // Load saved trial_id and label from NVS flash
  prefs.begin("gg_collect", false);
  currentTrialId = prefs.getString("trial_id", "trial_01");
  String savedLabel = prefs.getString("label", "Optimal");
  if (isValidLabel(savedLabel)) {
    currentLabel = savedLabel;
  }

  // Mount LittleFS (format on first boot if needed)
  littleFsReady = LittleFS.begin(true);
  if (!littleFsReady) {
    Serial.println(F("# ERROR: LittleFS mount failed! Offline logging disabled."));
    setStatusLEDs(false, false, true);
    beep(200);
  }

  // Configure 12-bit ADC (0 - 4095)
  analogReadResolution(12);
  pinMode(SOIL_PIN, INPUT);
  pinMode(LDR_PIN, INPUT);

  dht.begin();
  delay(1500);  // Allow DHT sensor to stabilize

  setStatusLEDs(true, false, false);
  beep(60);
  delay(150);
  setStatusLEDs(false, false, false);

  printStatus();
  Serial.println(F("timestamp,trial_id,temperature,humidity,soil_moisture,light,label"));
}

void loop() {
  handleSerialCommand();

  if (!loggingEnabled) {
    setStatusLEDs(false, true, false);  // Yellow = Paused
    delay(50);
    return;
  }

  unsigned long now = millis();
  if (now - lastSampleTimeMs < sampleIntervalMs) {
    return;
  }
  lastSampleTimeMs = now;

  // Read DHT temperature (C) and humidity (%)
  float humidity = dht.readHumidity();
  float temperature = dht.readTemperature();

  if (isnan(humidity) || isnan(temperature)) {
    setStatusLEDs(false, false, true);  // Red = Sensor read error
    Serial.println(F("# ERROR: Failed to read from DHT sensor!"));
    beep(120);
    return;
  }

  // Read averaged 12-bit ADC values (0 - 4095)
  int soilMoisture = readAveragedADC(SOIL_PIN, ADC_SAMPLES);
  int lightRaw = readAveragedADC(LDR_PIN, ADC_SAMPLES);

  // Build CSV row: timestamp,trial_id,temperature,humidity,soil_moisture,light,label
  String csvRow = String(now) + "," +
                  currentTrialId + "," +
                  String(temperature, 2) + "," +
                  String(humidity, 2) + "," +
                  String(soilMoisture) + "," +
                  String(lightRaw) + "," +
                  currentLabel;

  // Stream to USB Serial AND save to LittleFS flash
  Serial.println(csvRow);
  appendRowToFlash(csvRow);

  // Brief green LED flash to indicate successful sample logged
  setStatusLEDs(true, false, false);
  delay(80);
  setStatusLEDs(false, false, false);
}
