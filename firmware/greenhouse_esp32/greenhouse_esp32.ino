/*
 * GreenhouseGuard - Live ESP32 IoT + ML Actuator Firmware
 *
 * Connects to Wi-Fi and an MQTT broker, publishes sensor readings to
 * `greenhouse/sensors`, receives ML-driven actuator commands on
 * `greenhouse/actuator`, monitors inference health on `greenhouse/health`,
 * and safely operates the ventilation servo and irrigation pump.
 *
 * Required Arduino Libraries:
 *   - DHT sensor library (by Adafruit)
 *   - Adafruit Unified Sensor
 *   - PubSubClient (by Nick O'Leary)
 *   - ArduinoJson (by Benoit Blanchon, v6 or v7)
 *   - ESP32Servo (by Kevin Harrington / John K. Bennett)
 *
 * Pinout matches firmware/data_collection/data_collection.ino and
 * firmware/servo_test/servo_test.ino.
 */

#include <Arduino.h>
#include <ArduinoJson.h>
#include <DHT.h>
#include <ESP32Servo.h>
#include <PubSubClient.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include "mqtt_secrets.h"

// -------------------- Wi-Fi & MQTT Config ----------------
// Values are loaded from mqtt_secrets.h (generated from mqtt_config.json).
const char* MQTT_USER      = MQTT_USERNAME;
const char* MQTT_PASS      = MQTT_PASSWORD;
const char* DEVICE_ID      = "esp32-greenhouse-01";

const char* TOPIC_SENSORS  = MQTT_TOPIC_SENSORS;
const char* TOPIC_ACTUATOR = MQTT_TOPIC_ACTUATOR;
const char* TOPIC_HEALTH   = MQTT_TOPIC_HEALTH;

// -------------------- Pin Definitions --------------------
#define DHT_PIN         4
#define SOIL_PIN        34   // ADC1 (Wi-Fi safe, input-only)
#define LDR_PIN         35   // ADC1 (Wi-Fi safe, input-only)

#define SERVO_PIN       18
#define PUMP_PIN        23

#define BUZZER_PIN      19
#define LED_GREEN_PIN   25
#define LED_YELLOW_PIN  26
#define LED_RED_PIN     27

#define BTN_SERVO_PIN   32   // Manual servo toggle (INPUT_PULLUP, pressed = LOW)
#define BTN_PUMP_PIN    33   // Manual pump toggle  (INPUT_PULLUP, pressed = LOW)

// -------------------- Sensor & Actuator Config -----------
// Change DHT11 to DHT22 if using a DHT22 sensor.
#define DHT_TYPE              DHT11
#define ADC_SAMPLES           10
#define SOIL_MIN_VALID_ADC    101    // Reject disconnected-probe <= 100 readings
#define PUBLISH_INTERVAL_MS   2000   // DHT11/DHT22 minimum safe interval (2s)

// Pump logic level: Active-LOW 5V relay.
// Uses open-drain for OFF (pinMode INPUT) so 5V VCC cannot latch through 3.3V HIGH.
#define PUMP_ACTIVE_LOW       1
#define PUMP_ON_LEVEL         LOW
#define PUMP_OFF_LEVEL        HIGH

void writePumpPin(bool turnOn) {
#if PUMP_ACTIVE_LOW
  if (turnOn) {
    pinMode(PUMP_PIN, OUTPUT);
    digitalWrite(PUMP_PIN, LOW);
  } else {
    pinMode(PUMP_PIN, INPUT);
  }
#else
  pinMode(PUMP_PIN, OUTPUT);
  digitalWrite(PUMP_PIN, turnOn ? HIGH : LOW);
#endif
}

// Continuous-rotation MG995 tuning (from firmware/servo_test/servo_test.ino).
// Set SERVO_IS_CONTINUOUS to 0 if using a standard positional 0-180 deg servo.
#define SERVO_IS_CONTINUOUS   1
#define STOP_US               1500
#define SPEED_OFFSET          130
#define FWD_TIME_MS           520
#define REV_TIME_MS           520
#define RAMP_STEP_MS          15
#define SERVO_NORMAL_DEG      0
#define SERVO_OPEN_DEG        90

// -------------------- Local Hardware Safety Limits -------
#define MAX_PUMP_ON_MS        10000UL  // Independent max continuous pump run (10s)
#define PUMP_COOLDOWN_MS      20000UL  // Settling cooldown after pump stops (20s)
#define COMMAND_TIMEOUT_MS    20000UL  // Safe fallback if no actuator cmd for 20s
#define RECONNECT_INTERVAL_MS 5000UL

DHT dht(DHT_PIN, DHT_TYPE);
Servo ventServo;
#if MQTT_USE_TLS
WiFiClientSecure wifiClient;
#else
WiFiClient wifiClient;
#endif
PubSubClient mqttClient(wifiClient);

// -------------------- Runtime State ----------------------
bool ventIsOpen            = false;
bool manualServoOverride   = false;
bool pumpIsOn              = false;
bool bridgeOnline          = false;
String currentPrediction   = "STARTUP";

unsigned long lastPublishMs     = 0;
unsigned long lastCommandMs     = 0;
unsigned long lastReconnectMs   = 0;
unsigned long pumpStartedAtMs   = 0;
unsigned long pumpCooldownUntil = 0;

// -------------------- Helpers ----------------------------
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

int readAveragedADC(int pin, int samples) {
  long sum = 0;
  for (int i = 0; i < samples; i++) {
    sum += analogRead(pin);
    delay(5);
  }
  return static_cast<int>(sum / samples);
}

void turnContinuousServoWithSoftStop(int direction, unsigned int cruiseMs) {
  int targetSpeed = SPEED_OFFSET * direction;
  ventServo.writeMicroseconds(STOP_US + targetSpeed);
  delay(cruiseMs);

  for (int step = 3; step >= 0; step--) {
    ventServo.writeMicroseconds(STOP_US + (targetSpeed * step) / 4);
    delay(RAMP_STEP_MS);
  }
  ventServo.writeMicroseconds(STOP_US);
}

void setVentilation(bool openFlap) {
  if (openFlap == ventIsOpen) {
    return;
  }

#if SERVO_IS_CONTINUOUS
  turnContinuousServoWithSoftStop(openFlap ? +1 : -1, openFlap ? FWD_TIME_MS : REV_TIME_MS);
#else
  ventServo.write(openFlap ? SERVO_OPEN_DEG : SERVO_NORMAL_DEG);
#endif

  ventIsOpen = openFlap;
  Serial.print(F("[ACTUATOR] Ventilation -> "));
  Serial.println(ventIsOpen ? F("OPEN") : F("NORMAL"));
}

void setPump(bool turnOn, const char* reason) {
  unsigned long now = millis();

  if (turnOn) {
    if (now < pumpCooldownUntil) {
      turnOn = false;
      reason = "local_cooldown_active";
    }
  }

  if (turnOn == pumpIsOn) {
    return;
  }

  if (turnOn) {
    writePumpPin(true);
    pumpIsOn = true;
    pumpStartedAtMs = now;
    Serial.print(F("[ACTUATOR] Pump -> ON ("));
    Serial.print(reason);
    Serial.println(F(")"));
  } else {
    writePumpPin(false);
    if (pumpIsOn) {
      pumpCooldownUntil = now + PUMP_COOLDOWN_MS;
    }
    pumpIsOn = false;
    pumpStartedAtMs = 0;
    Serial.print(F("[ACTUATOR] Pump -> OFF ("));
    Serial.print(reason);
    Serial.println(F(")"));
  }
}

void enterSafeFallback(const char* reason) {
  setPump(false, reason);
  if (!manualServoOverride) {
    setVentilation(false);
  }
  setStatusLEDs(false, false, true);
  Serial.print(F("[SAFETY] Safe fallback active: "));
  Serial.println(reason);
}

void updateStatusLEDsForPrediction(const String& prediction) {
  if (prediction == "Optimal") {
    setStatusLEDs(true, false, false);
  } else if (prediction == "Multiple_Stress" || prediction == "SAFE_FALLBACK" || prediction == "Soil_Out_Of_Pot") {
    setStatusLEDs(false, false, true);
  } else if (prediction == "Heat_Stress" || prediction == "Water_Stress" || prediction == "Low_Light" || prediction == "Overwatered") {
    setStatusLEDs(false, true, false);
  } else {
    setStatusLEDs(false, true, false);
  }
}

bool isKnownPredictionLabel(const String& label) {
  return label == "Optimal" ||
         label == "Heat_Stress" ||
         label == "Water_Stress" ||
         label == "Low_Light" ||
         label == "Multiple_Stress" ||
         label == "Overwatered" ||
         label == "Soil_Out_Of_Pot" ||
         label == "SAFE_FALLBACK";
}

// -------------------- MQTT Callback ----------------------
void onMqttMessage(char* topic, byte* payload, unsigned int length) {
  String topicStr(topic);
  JsonDocument doc;
  DeserializationError err = deserializeJson(doc, payload, length);
  if (err) {
    Serial.print(F("[MQTT] Malformed JSON on "));
    Serial.println(topicStr);
    return;
  }

  if (topicStr == TOPIC_HEALTH) {
    const char* status = doc["status"] | "";
    bool safeFallback = doc["safe_fallback"] | false;
    if (String(status) == "online" && !safeFallback) {
      bridgeOnline = true;
      Serial.println(F("[HEALTH] Inference bridge online."));
    } else {
      bridgeOnline = false;
      enterSafeFallback("inference_bridge_offline");
    }
    return;
  }

  if (topicStr != TOPIC_ACTUATOR) {
    return;
  }

  const char* predRaw = doc["prediction"] | "";
  const char* ventRaw = doc["ventilation"] | "";
  const char* pumpRaw = doc["pump"] | "";

  String prediction(predRaw);
  String vent(ventRaw);
  String pump(pumpRaw);

  // Reject unknown labels or invalid actuator commands (Handoff Section 18)
  if (!isKnownPredictionLabel(prediction) ||
      (vent != "OPEN" && vent != "NORMAL") ||
      (pump != "ON" && pump != "OFF")) {
    Serial.println(F("[MQTT] Rejected invalid/unknown actuator command."));
    enterSafeFallback("invalid_actuator_command");
    return;
  }

  lastCommandMs = millis();
  currentPrediction = prediction;

  if (prediction == "SAFE_FALLBACK") {
    enterSafeFallback(doc["reason"] | "bridge_safe_fallback");
    return;
  }

  if (!manualServoOverride) {
    setVentilation(vent == "OPEN");
  }
  setPump(pump == "ON", doc["reason"] | "mqtt_command");
  updateStatusLEDsForPrediction(prediction);
}

// -------------------- Connectivity -----------------------
void ensureWifiConnected() {
  if (WiFi.status() == WL_CONNECTED) {
    return;
  }

  enterSafeFallback("wifi_disconnected");
  Serial.print(F("[WIFI] Connecting to "));
  Serial.println(WIFI_SSID);

  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

  unsigned long startWait = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - startWait < 10000UL) {
    delay(250);
    Serial.print('.');
  }
  Serial.println();

  if (WiFi.status() == WL_CONNECTED) {
    Serial.print(F("[WIFI] Connected, IP: "));
    Serial.println(WiFi.localIP());
  } else {
    Serial.println(F("[WIFI] Connection attempt timed out."));
  }
}

void ensureMqttConnected() {
  if (WiFi.status() != WL_CONNECTED) {
    return;
  }
  if (mqttClient.connected()) {
    return;
  }

  unsigned long now = millis();
  if (now - lastReconnectMs < RECONNECT_INTERVAL_MS) {
    return;
  }
  lastReconnectMs = now;

  Serial.print(F("[MQTT] Connecting to "));
  Serial.print(MQTT_BROKER);
  Serial.print(':');
  Serial.println(MQTT_PORT);

  bool ok = false;
  if (strlen(MQTT_USER) > 0) {
    ok = mqttClient.connect(DEVICE_ID, MQTT_USER, MQTT_PASS);
  } else {
    ok = mqttClient.connect(DEVICE_ID);
  }

  if (ok) {
    Serial.println(F("[MQTT] Connected."));
    mqttClient.subscribe(TOPIC_ACTUATOR, 1);
    mqttClient.subscribe(TOPIC_HEALTH, 1);
    lastCommandMs = millis();
    setStatusLEDs(false, true, false);
    beep(40);
  } else {
    Serial.print(F("[MQTT] Connect failed, rc="));
    Serial.println(mqttClient.state());
    enterSafeFallback("mqtt_disconnected");
  }
}

// -------------------- Telemetry --------------------------
void publishSensorReading() {
  float humidity = dht.readHumidity();
  float temperature = dht.readTemperature();

  if (isnan(humidity) || isnan(temperature) ||
      humidity < 0.0f || humidity > 100.0f ||
      temperature < -20.0f || temperature > 80.0f) {
    Serial.println(F("[SENSOR] Invalid DHT reading; keeping pump OFF."));
    enterSafeFallback("invalid_dht_reading");
    return;
  }

  int soilMoisture = readAveragedADC(SOIL_PIN, ADC_SAMPLES);
  int lightRaw = readAveragedADC(LDR_PIN, ADC_SAMPLES);

  if (soilMoisture < SOIL_MIN_VALID_ADC || soilMoisture > 4095) {
    Serial.print(F("[SENSOR] Soil probe dropout (ADC="));
    Serial.print(soilMoisture);
    Serial.println(F("); keeping pump OFF."));
    enterSafeFallback("soil_probe_dropout");
    return;
  }

  JsonDocument doc;
  doc["device_id"] = DEVICE_ID;
  doc["temperature"] = roundf(temperature * 100.0f) / 100.0f;
  doc["humidity"] = roundf(humidity * 100.0f) / 100.0f;
  doc["soil_moisture"] = soilMoisture;
  doc["light"] = lightRaw;
  doc["ventilation_state"] = ventIsOpen ? "OPEN" : "NORMAL";
  doc["pump_state"] = pumpIsOn ? "ON" : "OFF";

  char buffer[256];
  size_t len = serializeJson(doc, buffer, sizeof(buffer));
  bool published = mqttClient.publish(TOPIC_SENSORS, buffer, len);

  if (published) {
    Serial.print(F("[MQTT -> sensors] "));
    Serial.println(buffer);
  } else {
    Serial.println(F("[MQTT] Publish to greenhouse/sensors failed."));
  }
}

// -------------------- Safety Watchdog --------------------
void enforceLocalSafetyLimits() {
  unsigned long now = millis();

  // Hard limit on continuous pump duration
  if (pumpIsOn && pumpStartedAtMs > 0 && (now - pumpStartedAtMs) >= MAX_PUMP_ON_MS) {
    setPump(false, "local_max_pump_duration");
    setStatusLEDs(false, true, false);
  }

  // Timeout if inference service hasn't responded recently
  if (mqttClient.connected() && lastCommandMs > 0 && (now - lastCommandMs) > COMMAND_TIMEOUT_MS) {
    if (pumpIsOn || ventIsOpen) {
      enterSafeFallback("actuator_command_timeout");
    }
  }
}

// -------------------- Manual Pushbuttons -----------------
struct ButtonState {
  int pin;
  int lastReading;
  int stableState;
  unsigned long lastChangeMs;
};

ButtonState buttons[2] = {
  {BTN_SERVO_PIN, HIGH, HIGH, 0},  // Index 0: Servo override switch
  {BTN_PUMP_PIN,  HIGH, HIGH, 0},  // Index 1: Pump toggle button
};
const unsigned long BUTTON_DEBOUNCE_MS = 50UL;

bool updateDebouncedState(int idx) {
  ButtonState& btn = buttons[idx];
  int reading = digitalRead(btn.pin);
  unsigned long now = millis();

  if (reading != btn.lastReading) {
    btn.lastChangeMs = now;
    btn.lastReading = reading;
  }

  if ((now - btn.lastChangeMs) >= BUTTON_DEBOUNCE_MS && reading != btn.stableState) {
    btn.stableState = reading;
    return true;  // State changed
  }
  return false;
}

void handleManualButtons() {
  // GPIO 32: Latching ON/OFF switch for manual door override
  if (updateDebouncedState(0)) {
    manualServoOverride = (buttons[0].stableState == LOW);
    lastCommandMs = millis();
    setVentilation(manualServoOverride);
    beep(30);
    Serial.println(manualServoOverride
      ? F("[SWITCH] Manual servo override ON -> Door OPEN.")
      : F("[SWITCH] Manual servo override OFF -> Returning to auto mode."));
  }

  // GPIO 33: Momentary pushbutton for manual pump toggle
  if (updateDebouncedState(1) && buttons[1].stableState == LOW) {
    lastCommandMs = millis();
    setPump(!pumpIsOn, "manual_button");
    beep(30);
    Serial.println(F("[BUTTON] Manual pump toggle."));
  }
}

// -------------------- Setup & Loop -----------------------
void setup() {
  Serial.begin(115200);
  delay(500);

  writePumpPin(false);

  pinMode(BUZZER_PIN, OUTPUT);
  pinMode(LED_GREEN_PIN, OUTPUT);
  pinMode(LED_YELLOW_PIN, OUTPUT);
  pinMode(LED_RED_PIN, OUTPUT);
  pinMode(BTN_SERVO_PIN, INPUT_PULLUP);
  pinMode(BTN_PUMP_PIN, INPUT_PULLUP);
  setStatusLEDs(false, true, false);

  ventServo.setPeriodHertz(50);
  ventServo.attach(SERVO_PIN, 500, 2500);
#if SERVO_IS_CONTINUOUS
  ventServo.writeMicroseconds(STOP_US);
#else
  ventServo.write(SERVO_NORMAL_DEG);
#endif

  analogReadResolution(12);
  pinMode(SOIL_PIN, INPUT);
  pinMode(LDR_PIN, INPUT);

  dht.begin();
  delay(1500);

#if MQTT_USE_TLS
  // Skip root CA verification for prototyping with EMQX Cloud TLS (port 8883)
  wifiClient.setInsecure();
#endif

  mqttClient.setServer(MQTT_BROKER, MQTT_PORT);
  mqttClient.setBufferSize(512);
  mqttClient.setCallback(onMqttMessage);

  ensureWifiConnected();
  ensureMqttConnected();
}

void loop() {
  handleManualButtons();
  ensureWifiConnected();
  ensureMqttConnected();

  if (mqttClient.connected()) {
    mqttClient.loop();
  }

  enforceLocalSafetyLimits();

  unsigned long now = millis();
  if (mqttClient.connected() && (now - lastPublishMs) >= PUBLISH_INTERVAL_MS) {
    lastPublishMs = now;
    publishSensorReading();
  }
}
