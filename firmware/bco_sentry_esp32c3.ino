/*
  ====================================================================================
  Blackout Contingency Orchestrator (BCO) — Sentry Firmware (v1.1)
  Target Board : ESP32-C3 SuperMini / DevKitM-1 (RISC-V 160MHz)
  Framework    : Arduino C++
  Purpose      : High-speed Pre-Diode Mains AC Grid Sensing & Fast-Path UDP Telemetry
  Port         : UDP 50505
  ====================================================================================
*/

#include <WiFi.h>
#include <WiFiUdp.h>

// -----------------------------------------------------------------------------------
// CONFIGURATION PARAMETERS
// -----------------------------------------------------------------------------------
#define WIFI_SSID           "YOUR_WIFI_SSID"        // Home Router Wi-Fi SSID
#define WIFI_PASSWORD       "YOUR_WIFI_PASSWORD"    // Home Router Wi-Fi Password

#define UDP_PORT            50505
#define UDP_TARGET_IP       "192.168.1.255"        // Subnet Broadcast
#define UDP_FALLBACK_IP     "192.168.1.2"          // Workstation AM5 Unicast Fallback

#define PIN_ADC_SENSE       2                      // GPIO 2: ADC1_CH2 (Pre-D1 Mains Sense Tap)
#define PIN_STATUS_LED      8                      // GPIO 8: Onboard LED (Active LOW on SuperMini)

#define HEARTBEAT_HZ        4                      // 4 Hz routine telemetry
#define HEARTBEAT_INTERVAL  (1000 / HEARTBEAT_HZ)  // 250 ms

// Grid Voltage Sensing Thresholds (12-bit ADC, 11dB Attenuation ~ 0 - 3.3V)
// Nominal V_sense Pre-Diode: 5.00V * (18k / 28k) = 3.214V (~3988 counts)
// Drop Threshold: V_sense < 2.0V or raw ADC < 2480 counts
#define ADC_MAINS_THRESHOLD 2480                   // Threshold raw ADC count (~2.00V)
#define V_SENSE_THRESHOLD   2.00f                  // Volts threshold at ADC pin

// -----------------------------------------------------------------------------------
// GLOBAL INSTANCES & STATE
// -----------------------------------------------------------------------------------
WiFiUDP udpClient;
unsigned long lastHeartbeatMillis = 0;
unsigned long lastLedBlinkMillis = 0;
uint32_t packetSequence = 0;
bool ledState = false;

// Grid state: 1 = Normal Grid Healthy, 0 = Mains Blackout / Drop
int currentGridState = 1;
bool emergencyBurstSent = false;

// Moving average filter for smooth routine telemetries
const int FILTER_SAMPLES = 8;
int adcReadings[FILTER_SAMPLES];
int filterIndex = 0;
long totalAdc = 0;

// -----------------------------------------------------------------------------------
// HELPER: FILTERED ADC READING
// -----------------------------------------------------------------------------------
int getFilteredADC() {
  totalAdc -= adcReadings[filterIndex];
  int reading = analogRead(PIN_ADC_SENSE);
  adcReadings[filterIndex] = reading;
  totalAdc += reading;
  filterIndex = (filterIndex + 1) % FILTER_SAMPLES;
  return totalAdc / FILTER_SAMPLES;
}

// -----------------------------------------------------------------------------------
// SETUP INITIALIZATION
// -----------------------------------------------------------------------------------
void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.println("\n[BCO-SENTRY] Initializing ESP32-C3 Sentry Node v1.1...");

  pinMode(PIN_STATUS_LED, OUTPUT);
  digitalWrite(PIN_STATUS_LED, HIGH); // LED Off initially (Active-LOW on SuperMini)

  // Configure ADC1_CH2 (GPIO 2) with 12-bit resolution and 11dB attenuation
  analogReadResolution(12); // 0 - 4095 counts
  analogSetPinAttenuation(PIN_ADC_SENSE, ADC_11db); // Full scale ~ 3.3V

  // Prime the moving average buffer
  for (int i = 0; i < FILTER_SAMPLES; i++) {
    adcReadings[i] = analogRead(PIN_ADC_SENSE);
    totalAdc += adcReadings[i];
    delay(5);
  }

  // Connect to Wi-Fi
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.print("[BCO-SENTRY] Connecting to Wi-Fi");

  int attempts = 0;
  while (WiFi.status() != WL_CONNECTED && attempts < 25) {
    delay(200);
    digitalWrite(PIN_STATUS_LED, !digitalRead(PIN_STATUS_LED));
    Serial.print(".");
    attempts++;
  }

  if (WiFi.status() == WL_CONNECTED) {
    Serial.println("\n[BCO-SENTRY] Wi-Fi Connected!");
    Serial.printf("[BCO-SENTRY] Node IP: %s, RSSI: %d dBm\n", WiFi.localIP().toString().c_str(), WiFi.RSSI());
    digitalWrite(PIN_STATUS_LED, LOW); // Solid LED On indicating connected
  } else {
    Serial.println("\n[BCO-SENTRY] Warning: Initial Wi-Fi connection timed out. Auto-reconnect active.");
  }

  udpClient.begin(UDP_PORT);
  Serial.printf("[BCO-SENTRY] UDP Ready on Port %d\n", UDP_PORT);
}

// -----------------------------------------------------------------------------------
// HELPER: TRANSMIT EMERGENCY 3X BURST
// -----------------------------------------------------------------------------------
void sendEmergencyMainsFailBurst(float vSense, int rssi) {
  char emergencyPayload[192];
  snprintf(
    emergencyPayload,
    sizeof(emergencyPayload),
    "{\"node\": \"BCO_SENTRY_HW\", \"status\": \"MAINS_FAIL\", \"v_sense\": %.3f, \"rssi\": %d, \"uptime_ms\": %lu}",
    vSense,
    rssi,
    millis()
  );

  // Instantaneous back-to-back 3x packet burst to overcome possible UDP packet loss
  for (int burst = 0; burst < 3; burst++) {
    // Primary Broadcast
    udpClient.beginPacket(UDP_TARGET_IP, UDP_PORT);
    udpClient.write((const uint8_t*)emergencyPayload, strlen(emergencyPayload));
    udpClient.endPacket();

    // Fallback Unicast directly to AM5 Workstation
    udpClient.beginPacket(UDP_FALLBACK_IP, UDP_PORT);
    udpClient.write((const uint8_t*)emergencyPayload, strlen(emergencyPayload));
    udpClient.endPacket();

    delay(2); // 2ms separation between burst frames
  }

  Serial.printf("[FAST-PATH-EMERGENCY] Burst 3x MAINS_FAIL sent! V_sense: %.3fV\n", vSense);
  digitalWrite(PIN_STATUS_LED, HIGH); // Alarm LED state
}

// -----------------------------------------------------------------------------------
// MAIN EXECUTION LOOP
// -----------------------------------------------------------------------------------
void loop() {
  unsigned long currentMillis = millis();

  // 1. Check Wi-Fi Connection State
  if (WiFi.status() != WL_CONNECTED) {
    if (currentMillis - lastLedBlinkMillis >= 100) {
      lastLedBlinkMillis = currentMillis;
      ledState = !ledState;
      digitalWrite(PIN_STATUS_LED, ledState); // Rapid flashing when disconnected
    }
    return;
  }

  // 2. FAST-PATH DROP DETECTION (Read on EVERY loop cycle, no 250ms wait!)
  int rawAdcInstant = analogRead(PIN_ADC_SENSE);
  float vSenseInstant = (rawAdcInstant / 4095.0f) * 3.3f;

  if (rawAdcInstant < ADC_MAINS_THRESHOLD || vSenseInstant < V_SENSE_THRESHOLD) {
    // Mains AC drop detected!
    if (currentGridState == 1 || !emergencyBurstSent) {
      currentGridState = 0;
      emergencyBurstSent = true;
      sendEmergencyMainsFailBurst(vSenseInstant, WiFi.RSSI());
    }
  } else {
    // Mains healthy
    if (currentGridState == 0) {
      // Hysteresis recovery
      if (rawAdcInstant > (ADC_MAINS_THRESHOLD + 200)) {
        currentGridState = 1;
        emergencyBurstSent = false;
        Serial.println("[BCO-SENTRY] AC Mains Restored!");
      }
    }
  }

  // 3. ROUTINE TELEMETRY (4Hz, Every 250 ms when Mains Healthy)
  if (currentMillis - lastHeartbeatMillis >= HEARTBEAT_INTERVAL) {
    lastHeartbeatMillis = currentMillis;

    int filteredAdc = getFilteredADC();
    float vSenseRoutine = (filteredAdc / 4095.0f) * 3.3f;
    int rssi = WiFi.RSSI();

    if (currentGridState == 1) {
      char routinePayload[192];
      snprintf(
        routinePayload,
        sizeof(routinePayload),
        "{\"node\": \"BCO_SENTRY_HW\", \"seq\": %u, \"grid_state\": 1, \"v_sense\": %.3f, \"rssi\": %d, \"uptime_ms\": %lu}",
        packetSequence++,
        vSenseRoutine,
        rssi,
        currentMillis
      );

      udpClient.beginPacket(UDP_TARGET_IP, UDP_PORT);
      udpClient.write((const uint8_t*)routinePayload, strlen(routinePayload));
      udpClient.endPacket();

      // Toggle status LED on each routine heartbeat
      ledState = !ledState;
      digitalWrite(PIN_STATUS_LED, ledState);
    }
  }
}
