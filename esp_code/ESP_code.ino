#include <WiFi.h>
#include <WebServer.h>
#include <PubSubClient.h>
#include <ESP32Servo.h>
#include <ArduinoJson.h>

// ======================
// WiFi / MQTT instellingen
// ======================
const char* WIFI_SSID = "appel";
const char* WIFI_PASS = "L4k0S3njU7";

const char* MQTT_HOST = "10.115.135.100";//"10.115.135.190";//"172.20.10.3";//"broker.emqx.io";//"172.20.10.2";
const uint16_t MQTT_PORT = 1883;
const char* MQTT_USER = "";
const char* MQTT_PASS = "";

const int ROBOT_ID = 1; // Pas ID aan voor verschillende robots
int commandSequence = 0;

// ======================
// Servo pinnen
// ======================
// Pas dit aan als board D7/D8 anders mapped
const int LEFT_SERVO_PIN  = 20;   // D9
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
unsigned long TURN_90_MS = 1000;  // afstellen op chassis
unsigned long DIST_PER_SEC = 5;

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

int distance = 0;
unsigned long driveForwardsUntil = 0;
bool drivingForwards = false;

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

  if (speed == 0) return stopUs;

  int delta = map(abs(speed), 0, 100, 0, MAX_DELTA_US);
  if (invert) delta = -delta;
  if (speed > 0) return stopUs + delta;
  return stopUs - delta;
}

void writeMotors(int leftSpeed, int rightSpeed) {
  int leftUs = speedToUs(leftSpeed, LEFT_STOP_US, LEFT_INVERT);
  int rightUs = speedToUs(rightSpeed, RIGHT_STOP_US, RIGHT_INVERT);

  leftServo.writeMicroseconds(leftUs);
  rightServo.writeMicroseconds(rightUs);
  Serial.print("Motors: ");
  Serial.print(leftUs);
  Serial.print(" | ");
  Serial.println(rightUs);
}

void stopMotors() {
  mqttThrottle = 0;
  writeMotors(0, 0);
  Serial.println("Stopping motors");
}

void applyDriveFromActiveSource() {
  // Turn
  if (localOverrideActive) {
    Serial.print("Turning for ");
    Serial.println(localOverrideUntil - millis());
    if (millis() < localOverrideUntil) {
      writeMotors(overrideLeft, overrideRight);
      return;
    } else {
      localOverrideActive = false;
      stopMotors();
      mqttThrottle = DEFAULT_SPEED;
      driveForwardsUntil = millis() + (distance / DIST_PER_SEC * 1000); // Calculate driveForwards time
      drivingForwards = true;
    }
  }

  // Drive forwards
  if (drivingForwards) {
    if (millis() < driveForwardsUntil) {
      Serial.print("Driving forwards for ");
      Serial.println(driveForwardsUntil - millis());
      int throttle = mqttThrottle;
      int direction = mqttDirection;

      throttle = clampSpeed(throttle);
      direction = clampDir(direction);

      int effective = throttle * direction;

      // Beide wielen gelijk voor rijden/achteruit
      writeMotors(effective, effective);
      return;
    }

    // Stop
    drivingForwards = false;
    stopMotors();
    return;
  }

  // Idle
  writeMotors(0, 0);
}

void startTimedTurn(int leftSpeed, int rightSpeed, unsigned long durationMs) {
  Serial.println("Starting turn");
  Serial.print("Speeds: ");
  Serial.print(leftSpeed);
  Serial.print(" | ");
  Serial.println(rightSpeed);
  
  Serial.print("Duration: ");
  Serial.println(durationMs);

  localOverrideActive = true;
  localOverrideUntil = millis() + durationMs;
  overrideLeft = clampSpeed(leftSpeed);
  overrideRight = clampSpeed(rightSpeed);
  writeMotors(overrideLeft, overrideRight);
}

void handleCarCommand(const String& msg) {
  Serial.print("Received: ");
  Serial.println(msg);

  JsonDocument doc;
  DeserializationError error = deserializeJson(doc, msg);

  if (error) {
    Serial.println("JSON parse failed");
    return;
  }

  String command = doc["command"].as<String>();
  Serial.print("-> Command: ");
  Serial.println(command);

  int robotID = doc["robot_id"].as<int>();
  if (robotID != ROBOT_ID) {
    Serial.println("Wrong robot id");
    return;
  }

  int sequence = doc["sequence"].as<int>();
  if (sequence <= commandSequence) {
    Serial.println("Sequence number behind");
    return;
  }
  commandSequence = sequence;

  if (command == "stop") {
    Serial.println("Received command STOP");
    localOverrideActive = false;
    mqttThrottle = 0;
    stopMotors();
  } else if (command == "move") {
    Serial.println("Received command MOVE");
    float turn = doc["turn"];
    Serial.print("-> Turn: ");
    Serial.println(turn);

    distance = doc["distance"];
    Serial.print("-> Distance: ");
    Serial.println(distance);

    int leftspeed = (turn > 0) ? DEFAULT_SPEED : -DEFAULT_SPEED;
    float turnTime = TURN_90_MS / (PI / 2) * turn;
    if (turnTime < 0) turnTime = turnTime * -1;
    startTimedTurn(leftspeed, -leftspeed, turnTime);
    mqttThrottle = DEFAULT_SPEED;
  }
}

void mqttCallback(char* topic, byte* payload, unsigned int length) {
  Serial.println("=== Received MQTT ===");
  Serial.print("-> Topic: ");
  Serial.println(topic);

  String msg;
  msg.reserve(length);

  for (unsigned int i = 0; i < length; i++) {
    msg += (char)payload[i];
  }
  Serial.print("-> Message: ");
  Serial.println(msg);

  if (strcmp(topic, ROBOT_TOPIC) != 0) {
    Serial.println("-> Wrong topic");
    return;
  }
  handleCarCommand(msg);
}

void connectMQTT() {
  if (mqtt.connected()) {
    //Serial.println("Already connected");
    return;
  }
  if (millis() - lastMqttReconnectAttempt < 5000) {
    //Serial.println("Still on cooldown");
    return;
  }
  Serial.println("Connecting to MQTT...");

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
    Serial.println("Successfully connected MQTT. Subscribing to topics...");
    mqtt.subscribe(ROBOT_TOPIC);
    Serial.println("Done");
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