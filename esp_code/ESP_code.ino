#include <WiFi.h>
#include <WebServer.h>
#include <PubSubClient.h>
#include <ESP32Servo.h>
#include <ArduinoJson.h>

// ======================
// WiFi / MQTT instellingen
// ======================
const char* WIFI_SSID = "JOUW_WIFI_NAAM";
const char* WIFI_PASS = "JOUW_WIFI_WACHTWOORD";

const char* MQTT_HOST = "172.20.10.3";
const uint16_t MQTT_PORT = 1883;
const char* MQTT_USER = "";
const char* MQTT_PASS = "";

const int ROBOT_ID = 1; // Pas ID aan voor verschillende robots

// ======================
// Servo pinnen
// ======================
// Pas dit aan als board D7/D8 anders mapped
const int LEFT_SERVO_PIN  = 17;   // D7
const int RIGHT_SERVO_PIN = 19;   // D8

// ======================
// Servo calibratie
// Continuous rotation servo:
// 1500us = stop
// lager  = één richting
// hoger  = andere richting
// ======================
const int LEFT_STOP_US  = 1500;
const int RIGHT_STOP_US = 1500;

// Als een wiel “verkeerd om” loopt, zet deze op true
const bool LEFT_INVERT  = false;
const bool RIGHT_INVERT = true;

// Snelheidsinstellingen
const int MAX_DELTA_US = 400;   // maximale afwijking t.o.v. stop (versnelling)
const int DEFAULT_SPEED = 70;    // 0..100

// Draaitijd voor ongeveer 90 graden
unsigned long TURN_90_MS = 520;  // afstellen op chassis

// ======================
// MQTT topics
// ======================
char ROBOT_TOPIC[64];

// ======================
// Objecten
// ======================
WiFiClient espClient;
PubSubClient mqtt(espClient);
Servo leftServo;
Servo rightServo;

// ======================
// Besturingstoestand
// ======================
int mqttThrottle = 0;     // -100..100
int mqttDirection = 1;    // 1 of -1

bool localOverrideActive = false;
unsigned long localOverrideUntil = 0;
int overrideLeft = 0;
int overrideRight = 0;

unsigned long lastMqttReconnectAttempt = 0;

// ======================
// Hulpfuncties
// ======================
int clampSpeed(int v) {
  if (v < -100) return -100;
  if (v > 100) return 100;
  return v;
}

int clampDir(int d) {
  return (d >= 0) ? 1 : -1;
}

int speedToUs(int speed, int stopUs, bool invert) {
  speed = clampSpeed(speed);
  if (invert) speed = -speed;

  if (speed == 0) return stopUs;

  int delta = map(abs(speed), 0, 100, 0, MAX_DELTA_US);
  if (speed > 0) return stopUs + delta;
  return stopUs - delta;
}

void writeMotors(int leftSpeed, int rightSpeed) {
  int leftUs = speedToUs(leftSpeed, LEFT_STOP_US, LEFT_INVERT);
  int rightUs = speedToUs(rightSpeed, RIGHT_STOP_US, RIGHT_INVERT);

  leftServo.writeMicroseconds(leftUs);
  rightServo.writeMicroseconds(rightUs);
}

void stopMotors() {
  writeMotors(0, 0);
  mqttThrottle = 0;
}

void applyDriveFromActiveSource() {
  if (localOverrideActive) {
    if (millis() < localOverrideUntil) {
      writeMotors(overrideLeft, overrideRight);
      return;
    } else {
      localOverrideActive = false;
      stopMotors();
    }
  }

  int throttle = mqttThrottle;
  int direction = mqttDirection;

  throttle = clampSpeed(throttle);
  direction = clampDir(direction);

  int effective = throttle * direction;

  // Beide wielen gelijk voor rijden/achteruit
  writeMotors(effective, effective);
}

void startTimedTurn(int leftSpeed, int rightSpeed, unsigned long durationMs) {
  localOverrideActive = true;
  localOverrideUntil = millis() + durationMs;
  overrideLeft = clampSpeed(leftSpeed);
  overrideRight = clampSpeed(rightSpeed);
  writeMotors(overrideLeft, overrideRight);
}

void handleCarCommand(const String& msg) {
  JsonDocument doc;
  DeserializationError error = deserializeJson(doc, msg);

  if (error) {
    Serial.println("JSON parse failed");
    return;
  }

  String command = doc["command"].as<String>();
  float turn = doc["turn"];
  float distance = doc["distance"];

  if (command == "stop") {
    mqttThrottle = 0;
    stopMotors();
  } else if (command == "move") {
    int leftspeed = (turn > 0) ? 70 : -70;
    float turnTime = TURN_90_MS / (PI / 2) * turn;
    if (turnTime < 0) turnTime = turnTime * -1;
    startTimedTurn(leftspeed, -leftspeed, turnTime);
    mqttThrottle = DEFAULT_SPEED;
  }
}

void mqttCallback(char* topic, byte* payload, unsigned int length) {
  String msg;
  msg.reserve(length);

  for (unsigned int i = 0; i < length; i++) {
    msg += (char)payload[i];
  }

  if (strcmp(topic, ROBOT_TOPIC) != 0) return;
  handleCarCommand(msg);
}

void connectMQTT() {
  if (mqtt.connected()) return;
  if (millis() - lastMqttReconnectAttempt < 5000) return;

  lastMqttReconnectAttempt = millis();

  String clientId = "ESP32C6-RC-";
  clientId += String((uint32_t)ESP.getEfuseMac(), HEX);

  bool ok;
  if (strlen(MQTT_USER) > 0) {
    ok = mqtt.connect(clientId.c_str(), MQTT_USER, MQTT_PASS);
  } else {
    ok = mqtt.connect(clientId.c_str());
  }

  if (ok) {
    mqtt.subscribe(ROBOT_TOPIC);
  }
}

// ======================
// Setup
// ======================
void setup() {
  snprintf(ROBOT_TOPIC, sizeof(ROBOT_TOPIC), "swarm/robots/%d/commands", ROBOT_ID);

  Serial.begin(115200);
  delay(500);

  // Servo setup
  leftServo.setPeriodHertz(50);
  rightServo.setPeriodHertz(50);

  leftServo.attach(LEFT_SERVO_PIN, 500, 2400);
  rightServo.attach(RIGHT_SERVO_PIN, 500, 2400);

  stopMotors();

  if (strlen(WIFI_SSID) > 0) {
    WiFi.begin(WIFI_SSID, WIFI_PASS);

    Serial.print("Verbinden met WiFi");
    unsigned long start = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - start < 15000) {
      delay(500);
      Serial.print(".");
    }
    Serial.println();

    if (WiFi.status() == WL_CONNECTED) {
      Serial.print("STA IP: ");
      Serial.println(WiFi.localIP());
    } else {
      Serial.println("Geen STA-verbinding.");
    }
  }

  // MQTT
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setCallback(mqttCallback);
  mqtt.setBufferSize(512);
}

// ======================
// Loop
// ======================
void loop() {
  //server.handleClient();

  if (!mqtt.connected()) {
    connectMQTT();
  } else {
    mqtt.loop();
  }

  applyDriveFromActiveSource();

  delay(2);
}