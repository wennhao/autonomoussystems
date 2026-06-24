#include <WiFi.h>
#include <WebServer.h>
#include <PubSubClient.h>
#include <ESP32Servo.h>

// ======================
// WiFi / MQTT instellingen
// ======================
const char* WIFI_SSID = "JOUW_WIFI_NAAM";
const char* WIFI_PASS = "JOUW_WIFI_WACHTWOORD";

const char* MQTT_HOST = "192.168.1.10";
const uint16_t MQTT_PORT = 1883;
const char* MQTT_USER = "";
const char* MQTT_PASS = "";

// Access Point
const char* AP_SSID = "ESP32C6-RC-Auto";
const char* AP_PASS = "12345678";

// ======================
// Servo pinnen
// ======================
// Pas dit aan als jouw board D7/D8 anders mapped
const int LEFT_SERVO_PIN  = 7;   // D7
const int RIGHT_SERVO_PIN = 8;   // D8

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
const int MAX_DELTA_US = 400;   // maximale afwijking t.o.v. stop
const int DEFAULT_SPEED = 70;    // 0..100

// Draaitijd voor ongeveer 90 graden
unsigned long TURN_90_MS = 520;  // afstellen op jouw chassis

// ======================
// MQTT topics
// ======================
const char* TOPIC_THROTTLE_SET = "home/esp32c6/car/throttle/set";   // -100..100
const char* TOPIC_DIRECTION_SET = "home/esp32c6/car/direction/set"; // 1 of -1
const char* TOPIC_CMD = "home/esp32c6/car/cmd";                     // stop, forward, backward, flip, left90, right90

const char* TOPIC_THROTTLE_STATE = "home/esp32c6/car/throttle/state";
const char* TOPIC_DIRECTION_STATE = "home/esp32c6/car/direction/state";
const char* TOPIC_MODE_STATE = "home/esp32c6/car/mode";
const char* TOPIC_ONLINE = "home/esp32c6/car/online";

// ======================
// Objecten
// ======================
WiFiClient espClient;
PubSubClient mqtt(espClient);
WebServer server(80);
Servo leftServo;
Servo rightServo;

// ======================
// Besturingstoestand
// ======================
int mqttThrottle = 0;     // -100..100
int mqttDirection = 1;    // 1 of -1

int localThrottle = 0;
int localDirection = 1;

bool localOverrideActive = false;
unsigned long localOverrideUntil = 0;
int overrideLeft = 0;
int overrideRight = 0;

unsigned long lastMqttReconnectAttempt = 0;
unsigned long lastStatePublish = 0;

// ======================
// HTML
// ======================
const char INDEX_HTML[] PROGMEM = R"rawliteral(
<!DOCTYPE html>
<html>
<head>
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta charset="utf-8">
  <title>ESP32-C6 RC Auto</title>
  <style>
    body { font-family: Arial, sans-serif; margin: 20px; background: #f4f4f4; }
    .card {
      max-width: 520px; margin: auto; background: white; padding: 20px;
      border-radius: 16px; box-shadow: 0 6px 24px rgba(0,0,0,0.08);
    }
    h2 { margin-top: 0; }
    .row { margin-bottom: 18px; }
    input[type=range] { width: 100%; }
    button {
      width: 100%; padding: 12px; border: 0; border-radius: 12px;
      background: #111827; color: white; font-size: 16px; margin-bottom: 10px;
    }
    .secondary { background: #374151; }
    .danger { background: #b91c1c; }
    .small { color: #555; font-size: 14px; }
    .value { font-weight: bold; }
    .grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 10px;
    }
  </style>
</head>
<body>
  <div class="card">
    <h2>ESP32-C6 RC Auto</h2>
    <p class="small">
      AP-clients: <span id="apClients">0</span> |
      Mode: <span id="mode">-</span> |
      Richting: <span id="dir">-</span>
    </p>

    <div class="row">
      <label>Snelheid: <span class="value" id="throttleValue">0</span></label>
      <input id="throttle" type="range" min="-100" max="100" value="0" oninput="throttleValue.innerText=this.value">
      <p class="small">Positief = vooruit, negatief = achteruit</p>
    </div>

    <button onclick="applyThrottle()">Pas snelheid toe</button>

    <div class="grid">
      <button class="secondary" onclick="setForward()">Vooruit</button>
      <button class="secondary" onclick="setBackward()">Achteruit</button>
      <button class="danger" onclick="stopCar()">Stop</button>
      <button class="secondary" onclick="flipDirection()">Richting omkeren</button>
    </div>

    <div style="height: 12px;"></div>

    <div class="grid">
      <button onclick="turnLeft90()">Draai 90° links</button>
      <button onclick="turnRight90()">Draai 90° rechts</button>
    </div>

    <p class="small">
      90° draaien is tijdgebaseerd. Als de draai niet exact klopt, pas dan <code>TURN_90_MS</code> aan in de code.
    </p>
  </div>

<script>
async function refreshState() {
  try {
    const r = await fetch('/state');
    const j = await r.json();
    throttle.value = j.localThrottle;
    throttleValue.innerText = j.localThrottle;
    apClients.innerText = j.apClients;
    mode.innerText = j.mode;
    dir.innerText = (j.localDirection === 1) ? "normaal" : "omgekeerd";
  } catch (e) {}
}

async function applyThrottle() {
  const value = document.getElementById('throttle').value;
  await fetch(`/set?throttle=${value}`);
  await refreshState();
}

async function setForward() {
  await fetch('/cmd?action=forward');
  await refreshState();
}

async function setBackward() {
  await fetch('/cmd?action=backward');
  await refreshState();
}

async function stopCar() {
  await fetch('/cmd?action=stop');
  await refreshState();
}

async function flipDirection() {
  await fetch('/cmd?action=flip');
  await refreshState();
}

async function turnLeft90() {
  await fetch('/cmd?action=left90');
  await refreshState();
}

async function turnRight90() {
  await fetch('/cmd?action=right90');
  await refreshState();
}

setInterval(refreshState, 2000);
refreshState();
</script>
</body>
</html>
)rawliteral";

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
}

bool apHasClient() {
  return WiFi.softAPgetStationNum() > 0;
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

  int throttle = apHasClient() ? localThrottle : mqttThrottle;
  int direction = apHasClient() ? localDirection : mqttDirection;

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

void publishState() {
  if (!mqtt.connected()) return;

  mqtt.publish(TOPIC_THROTTLE_STATE, String(apHasClient() ? localThrottle : mqttThrottle).c_str(), true);
  mqtt.publish(TOPIC_DIRECTION_STATE, String(apHasClient() ? localDirection : mqttDirection).c_str(), true);
  mqtt.publish(TOPIC_MODE_STATE, apHasClient() ? "ap" : "mqtt", true);
  mqtt.publish(TOPIC_ONLINE, "online", true);
}

void handleCarCommand(const String& action, bool localSource) {
  if (action == "stop") {
    if (localSource) localThrottle = 0;
    else mqttThrottle = 0;
    stopMotors();
  } else if (action == "forward") {
    if (localSource) localThrottle = DEFAULT_SPEED;
    else mqttThrottle = DEFAULT_SPEED;
  } else if (action == "backward") {
    if (localSource) localThrottle = -DEFAULT_SPEED;
    else mqttThrottle = -DEFAULT_SPEED;
  } else if (action == "flip") {
    if (localSource) localDirection *= -1;
    else mqttDirection *= -1;
  } else if (action == "left90") {
    // Linksom draaien: links achteruit, rechts vooruit
    startTimedTurn(-70, 70, TURN_90_MS);
  } else if (action == "right90") {
    // Rechtsom draaien: links vooruit, rechts achteruit
    startTimedTurn(70, -70, TURN_90_MS);
  }
}

void mqttCallback(char* topic, byte* payload, unsigned int length) {
  String t = String(topic);
  String msg;
  msg.reserve(length);

  for (unsigned int i = 0; i < length; i++) {
    msg += (char)payload[i];
  }

  bool localSource = false; // MQTT schrijft naar MQTT-state
  if (t == TOPIC_THROTTLE_SET) {
    mqttThrottle = clampSpeed(msg.toInt());
  } else if (t == TOPIC_DIRECTION_SET) {
    mqttDirection = clampDir(msg.toInt());
  } else if (t == TOPIC_CMD) {
    handleCarCommand(msg, localSource);
  }

  publishState();
}

void connectMQTT() {
  if (mqtt.connected()) return;
  if (millis() - lastMqttReconnectAttempt < 5000) return;

  lastMqttReconnectAttempt = millis();

  String clientId = "ESP32C6-RC-";
  clientId += String((uint32_t)ESP.getEfuseMac(), HEX);

  bool ok;
  if (strlen(MQTT_USER) > 0) {
    ok = mqtt.connect(clientId.c_str(), MQTT_USER, MQTT_PASS, TOPIC_ONLINE, 0, true, "offline");
  } else {
    ok = mqtt.connect(clientId.c_str(), TOPIC_ONLINE, 0, true, "offline");
  }

  if (ok) {
    mqtt.subscribe(TOPIC_THROTTLE_SET);
    mqtt.subscribe(TOPIC_DIRECTION_SET);
    mqtt.subscribe(TOPIC_CMD);
    mqtt.publish(TOPIC_ONLINE, "online", true);
    publishState();
  }
}

// ======================
// Web handlers
// ======================
void handleRoot() {
  server.send_P(200, "text/html", INDEX_HTML);
}

void handleSet() {
  bool localSource = true; // web = lokaal / AP
  if (server.hasArg("throttle")) {
    localThrottle = clampSpeed(server.arg("throttle").toInt());
  }
  if (server.hasArg("direction")) {
    localDirection = clampDir(server.arg("direction").toInt());
  }

  applyDriveFromActiveSource();
  publishState();
  server.send(200, "text/plain", "OK");
}

void handleCmd() {
  if (!server.hasArg("action")) {
    server.send(400, "text/plain", "Missing action");
    return;
  }

  String action = server.arg("action");
  handleCarCommand(action, true); // web = lokaal / AP
  publishState();
  server.send(200, "text/plain", "OK");
}

void handleState() {
  String json = "{";
  json += "\"apClients\":" + String(WiFi.softAPgetStationNum()) + ",";
  json += "\"mode\":\"" + String(apHasClient() ? "ap" : "mqtt") + "\",";
  json += "\"localThrottle\":" + String(localThrottle) + ",";
  json += "\"localDirection\":" + String(localDirection) + ",";
  json += "\"mqttThrottle\":" + String(mqttThrottle) + ",";
  json += "\"mqttDirection\":" + String(mqttDirection) + ",";
  json += "\"overrideActive\":" + String(localOverrideActive ? "true" : "false");
  json += "}";

  server.send(200, "application/json", json);
}

// ======================
// Setup
// ======================
void setup() {
  Serial.begin(115200);
  delay(500);

  // Servo setup
  leftServo.setPeriodHertz(50);
  rightServo.setPeriodHertz(50);

  leftServo.attach(LEFT_SERVO_PIN, 500, 2400);
  rightServo.attach(RIGHT_SERVO_PIN, 500, 2400);

  stopMotors();

  // WiFi AP + STA
  WiFi.mode(WIFI_AP_STA);
  WiFi.softAP(AP_SSID, AP_PASS);

  Serial.print("AP IP: ");
  Serial.println(WiFi.softAPIP());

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
      Serial.println("Geen STA-verbinding, AP blijft actief.");
    }
  }

  // Webserver
  server.on("/", HTTP_GET, handleRoot);
  server.on("/set", HTTP_GET, handleSet);
  server.on("/cmd", HTTP_GET, handleCmd);
  server.on("/state", HTTP_GET, handleState);
  server.begin();

  // MQTT
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setCallback(mqttCallback);
  mqtt.setBufferSize(256);
}

// ======================
// Loop
// ======================
void loop() {
  server.handleClient();

  if (!mqtt.connected()) {
    connectMQTT();
  } else {
    mqtt.loop();
  }

  applyDriveFromActiveSource();

  if (mqtt.connected() && millis() - lastStatePublish > 5000) {
    lastStatePublish = millis();
    publishState();
  }

  delay(2);
}