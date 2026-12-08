#include <ESP32Servo.h>

#define SERVO_PIN     18    // Matches SERVO_PIN in data_collection.ino
#define LED_PIN       2     // Onboard blue LED on ESP32 DevKit

// 360-degree continuous-rotation MG995 tuning:
// Lower speed + ramp-down reduces coasting/momentum overshoot.
#define STOP_US       1500  // Neutral stop pulse (tune ~1480-1520 if shaft creeps while stopped)
#define SPEED_OFFSET  130   // Gentler speed than 200 to minimize momentum
#define FWD_TIME_MS   520   // Cruise time forward (~90 deg; trim +-5 ms to cancel drift)
#define REV_TIME_MS   520   // Cruise time reverse (~90 deg; trim +-5 ms to cancel drift)
#define RAMP_STEP_MS  15    // Smooth deceleration step time before stopping
#define PAUSE_TIME_MS 1000  // 1 second full stop before each turn

Servo mg995;

// Runs in one direction (+1 or -1) for cruiseMs, then ramps down to STOP_US to reduce momentum
void turnWithSoftStop(int direction, unsigned int cruiseMs) {
  int targetSpeed = SPEED_OFFSET * direction;
  mg995.writeMicroseconds(STOP_US + targetSpeed);
  delay(cruiseMs);

  // Gentle 4-step ramp down to reduce coasting/overshoot
  for (int step = 3; step >= 0; step--) {
    mg995.writeMicroseconds(STOP_US + (targetSpeed * step) / 4);
    delay(RAMP_STEP_MS);
  }
  mg995.writeMicroseconds(STOP_US);
}

void setup() {
  pinMode(LED_PIN, OUTPUT);
  digitalWrite(LED_PIN, LOW);

  mg995.setPeriodHertz(50);            // Standard 50 Hz PWM for MG995
  mg995.attach(SERVO_PIN, 500, 2500);
  mg995.writeMicroseconds(STOP_US);
  delay(PAUSE_TIME_MS);                // Stop 1 second before first turn
}

void loop() {
  // Turn ~90 degrees forwards (LED ON)
  digitalWrite(LED_PIN, HIGH);
  turnWithSoftStop(+1, FWD_TIME_MS);
  delay(PAUSE_TIME_MS);                // Stop 1 second before turning back

  // Turn ~90 degrees backwards (LED OFF)
  digitalWrite(LED_PIN, LOW);
  turnWithSoftStop(-1, REV_TIME_MS);
  delay(PAUSE_TIME_MS);                // Stop 1 second before next turn
}
