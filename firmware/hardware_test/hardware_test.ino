/*
 * GreenhouseGuard - Hardware Component Test Sketch
 *
 * Interactive Serial Monitor menu (115200 baud) to test every sensor,
 * LED, buzzer, servo, pump relay, and switch/button individually.
 *
 * Required Libraries:
 *   - DHT sensor library (by Adafruit)
 *   - Adafruit Unified Sensor
 *   - ESP32Servo
 */

#include <Arduino.h>
#include <DHT.h>
#include <ESP32Servo.h>

// -------------------- Pin Definitions --------------------
#define DHT_PIN         4
#define SOIL_PIN        34
#define LDR_PIN         35

#define SERVO_PIN       18
#define PUMP_PIN        23

#define BUZZER_PIN      19
#define LED_GREEN_PIN   25
#define LED_BLUE_PIN    26
#define LED_RED_PIN     27

#define BTN_SERVO_PIN   32   // Latching switch (INPUT_PULLUP, LOW = ON)
#define BTN_PUMP_PIN    33   // Pushbutton      (INPUT_PULLUP, LOW = pressed)

// -------------------- Hardware Settings ------------------
#define DHT_TYPE        DHT11  // Change to DHT22 if using DHT22
#define PUMP_ACTIVE_LOW 1      // 1 = Active-LOW 5V relay (open-drain OFF)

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

// 4-pin RGB LED polarity: set to true if Common Cathode, false if Common Anode
#define RGB_COMMON_CATHODE true

// 360-degree continuous servo settings
#define STOP_US         1500
#define SPEED_OFFSET    300
#define TURN_TIME_MS    520

DHT dht(DHT_PIN, DHT_TYPE);
Servo ventServo;

void setRGB(bool r, bool g, bool b) {
  int onVal  = RGB_COMMON_CATHODE ? HIGH : LOW;
  int offVal = RGB_COMMON_CATHODE ? LOW  : HIGH;
  digitalWrite(LED_RED_PIN,   r ? onVal : offVal);
  digitalWrite(LED_GREEN_PIN, g ? onVal : offVal);
  digitalWrite(LED_BLUE_PIN,  b ? onVal : offVal);
}

void printMenu() {
  Serial.println(F("\n=== GreenhouseGuard Hardware Test ==="));
  Serial.println(F("  1 : Test Sensors (DHT, Soil, LDR)"));
  Serial.println(F("  2 : Test RGB LED (Red, Green, Blue, Yellow)"));
  Serial.println(F("  3 : Test Buzzer"));
  Serial.println(F("  4 : Test 360 Servo (Open CCW -> Wait -> Close CW)"));
  Serial.println(F("  5 : Test Pump Relay (ON 2s -> OFF)"));
  Serial.println(F("  6 : Test Switch (GPIO 32) & Button (GPIO 33) for 5s"));
  Serial.println(F("  a : Run ALL tests in sequence"));
  Serial.println(F("====================================="));
  Serial.print(F("Enter choice: "));
}

void testSensors() {
  Serial.println(F("\n[TEST 1] Reading Sensors..."));
  float t = dht.readTemperature();
  float h = dht.readHumidity();
  int soil = analogRead(SOIL_PIN);
  int ldr  = analogRead(LDR_PIN);

  if (isnan(t) || isnan(h)) {
    Serial.println(F("  DHT  : ERROR (check wiring on GPIO 4 & DHT_TYPE)"));
  } else {
    Serial.print(F("  DHT  : Temp = "));
    Serial.print(t, 1);
    Serial.print(F(" C, Humidity = "));
    Serial.print(h, 1);
    Serial.println(F(" %"));
  }
  Serial.print(F("  Soil : "));
  Serial.print(soil);
  Serial.println(F(" / 4095 (GPIO 34)"));
  Serial.print(F("  LDR  : "));
  Serial.print(ldr);
  Serial.println(F(" / 4095 (GPIO 35)"));
}

void testRGB() {
  Serial.println(F("\n[TEST 2] Testing 4-Pin RGB LED..."));
  Serial.println(F("  -> RED (GPIO 27)"));
  setRGB(true, false, false);
  delay(700);
  Serial.println(F("  -> GREEN (GPIO 25)"));
  setRGB(false, true, false);
  delay(700);
  Serial.println(F("  -> BLUE (GPIO 26)"));
  setRGB(false, false, true);
  delay(700);
  Serial.println(F("  -> YELLOW (Red + Green)"));
  setRGB(true, true, false);
  delay(700);
  setRGB(false, false, false);
  Serial.println(F("  RGB LED test complete."));
}

void testBuzzer() {
  Serial.println(F("\n[TEST 3] Testing Buzzer (GPIO 19)..."));
  for (int i = 0; i < 3; i++) {
    digitalWrite(BUZZER_PIN, HIGH);
    delay(120);
    digitalWrite(BUZZER_PIN, LOW);
    delay(120);
  }
  Serial.println(F("  Buzzer test complete."));
}

void testServo() {
  Serial.println(F("\n[TEST 4] Testing 360 Servo (GPIO 18)..."));
  Serial.println(F("  -> Opening (CCW)"));
  ventServo.writeMicroseconds(STOP_US + SPEED_OFFSET);
  delay(TURN_TIME_MS);
  ventServo.writeMicroseconds(STOP_US);

  delay(1500);

  Serial.println(F("  -> Closing (CW)"));
  ventServo.writeMicroseconds(STOP_US - SPEED_OFFSET);
  delay(TURN_TIME_MS);
  ventServo.writeMicroseconds(STOP_US);
  Serial.println(F("  Servo test complete."));
}

void testPump() {
  Serial.println(F("\n[TEST 5] Testing Pump Relay (GPIO 23) for 2 seconds..."));
  writePumpPin(true);
  delay(2000);
  writePumpPin(false);
  Serial.println(F("  Pump OFF. Relay test complete."));
}

void testInputs() {
  Serial.println(F("\n[TEST 6] Flip Switch (GPIO 32) & press Button (GPIO 33) within 5 seconds..."));
  unsigned long start = millis();
  int lastSw = -1;
  int lastBtn = -1;
  while (millis() - start < 5000UL) {
    int sw = digitalRead(BTN_SERVO_PIN);
    int btn = digitalRead(BTN_PUMP_PIN);
    if (sw != lastSw || btn != lastBtn) {
      Serial.print(F("  Switch (GPIO 32): "));
      Serial.print(sw == LOW ? F("ON ") : F("OFF"));
      Serial.print(F(" | Button (GPIO 33): "));
      Serial.println(btn == LOW ? F("PRESSED") : F("RELEASED"));
      lastSw = sw;
      lastBtn = btn;
    }
    delay(50);
  }
  Serial.println(F("  Input test complete."));
}

void setup() {
  Serial.begin(115200);
  delay(500);

  writePumpPin(false);

  pinMode(BUZZER_PIN, OUTPUT);
  pinMode(LED_RED_PIN, OUTPUT);
  pinMode(LED_GREEN_PIN, OUTPUT);
  pinMode(LED_BLUE_PIN, OUTPUT);
  setRGB(false, false, false);

  pinMode(BTN_SERVO_PIN, INPUT_PULLUP);
  pinMode(BTN_PUMP_PIN, INPUT_PULLUP);

  ESP32PWM::allocateTimer(0);
  ventServo.setPeriodHertz(50);
  ventServo.attach(SERVO_PIN, 500, 2500);
  ventServo.writeMicroseconds(STOP_US);

  analogReadResolution(12);
  pinMode(SOIL_PIN, INPUT);
  pinMode(LDR_PIN, INPUT);

  dht.begin();
  delay(1000);

  printMenu();
}

void loop() {
  if (!Serial.available()) {
    return;
  }

  char choice = Serial.read();
  if (choice == '\n' || choice == '\r' || choice == ' ') {
    return;
  }

  switch (choice) {
    case '1': testSensors(); break;
    case '2': testRGB(); break;
    case '3': testBuzzer(); break;
    case '4': testServo(); break;
    case '5': testPump(); break;
    case '6': testInputs(); break;
    case 'a':
    case 'A':
      testSensors();
      testRGB();
      testBuzzer();
      testServo();
      testPump();
      testInputs();
      break;
    default:
      Serial.println(F("\nUnknown option."));
      break;
  }
  printMenu();
}
