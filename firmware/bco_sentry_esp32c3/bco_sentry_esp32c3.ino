/*
  ====================================================================================
  Blackout Contingency Orchestrator (BCO) — Sentry Firmware (v1.2)
  Target Board : ESP32-C3 SuperMini / DevKitM-1 (RISC-V 160MHz)
  Framework    : Arduino C++
  Purpose      : High-speed Pre-Diode Mains AC Grid Sensing & Fast-Path UDP Telemetry
  Port         : UDP 50505
  ====================================================================================
*/

#include <WiFi.h>
#include <WiFiMulti.h>
#include <WiFiUdp.h>
#include <Preferences.h>
#include <esp_system.h>
#include <esp_wifi.h>
#include "wifi_secrets.h"

// -----------------------------------------------------------------------------------
// CONFIGURATION PARAMETERS
// -----------------------------------------------------------------------------------
#define UDP_PORT            50505

// Set false for real hardware Pre-D1 ADC sensing on GPIO 2.
// Set true ONLY for desk simulation without 5V connected to J1.
#define BENCH_TEST_MODE     false

#define PIN_ADC_SENSE       2                      // GPIO 2: ADC1_CH2 (Pre-D1 Mains Sense Tap)
#define PIN_STATUS_LED      8                      // GPIO 8: Onboard LED (Active LOW on SuperMini)

#define HEARTBEAT_HZ        4                      // 4 Hz routine telemetry
#define HEARTBEAT_INTERVAL  (1000 / HEARTBEAT_HZ)  // 250 ms

// Grid Voltage Sensing Thresholds (Calibrated mV on GPIO 2)
// Nominal V_sense Pre-Diode: 5.00V * (18k / 28k) = 3.214V
// Note: ESP32-C3 ADC_11db saturates above ~2.5V-3.1V depending on chip,
// while 2000mV drop threshold and 2200mV hysteresis sit inside linear calibrated range.
#define V_SENSE_DROP_MV     2000                   // Drop threshold: < 2.00V
#define V_SENSE_RECOVER_MV  2200                   // Hysteresis recovery: > 2.20V

// SoftAP Alive Beacon (Anti-False-Positive when Home Router dies while Mains stays healthy)
#define SOFTAP_BEACON_SSID          "BCO_MAINS_OK_NO_ROUTER"
#define SOFTAP_ACTIVATION_DELAY_MS  1500
#define WIFI_RETRY_INTERVAL_MS      15000
#define FULL_SCAN_RETRY_EVERY_N     4
#define STA_FULL_SCAN_TIMEOUT_MS    6000
#define SOFTAP_PAUSE_SETTLE_MS      150

// -----------------------------------------------------------------------------------
// GLOBAL INSTANCES & STATE
// -----------------------------------------------------------------------------------
WiFiMulti wifiMulti;
WiFiUDP udpClient;
Preferences prefs;

unsigned long lastHeartbeatMillis = 0;
unsigned long lastLedBlinkMillis = 0;
unsigned long lastWifiCheckMillis = 0;
unsigned long wifiDisconnectedSince = 0;
uint8_t wifiRetryCount = 0;
uint32_t packetSequence = 0;
bool ledState = false;
bool udpStarted = false;
bool softApActive = false;

// Grid state: 1 = Normal Grid Healthy, 0 = Mains Blackout / Drop
int currentGridState = 1;
bool emergencyBurstSent = false;
String bootResetReason = "UNKNOWN";

// Moving average filter (in millivolts) for smooth routine telemetries
const int FILTER_SAMPLES = 8;
uint32_t adcMvReadings[FILTER_SAMPLES];
int filterIndex = 0;
uint32_t totalAdcMv = 0;

// Serial input buffer for diagnostic/Wi-Fi provisioning commands
String serialCmdBuffer;
bool benchFailInjected = false;

// -----------------------------------------------------------------------------------
// HELPER: NETWORK TARGETING
// -----------------------------------------------------------------------------------
IPAddress getBroadcastIP() {
  uint32_t ip = (uint32_t)WiFi.localIP();
  uint32_t mask = (uint32_t)WiFi.subnetMask();
  if (ip == 0 || mask == 0) {
    return IPAddress(255, 255, 255, 255);
  }
  return IPAddress(ip | (~mask));
}

String getFallbackUnicastIP() {
  String savedFallback = prefs.getString("fallback_ip", "");
  if (savedFallback.length() > 0) {
    IPAddress parsed;
    if (parsed.fromString(savedFallback) && (uint32_t)parsed != 0) {
      return parsed.toString();
    }
  }
  String activeSsid = WiFi.SSID();
  if (activeSsid == WIFI_SECONDARY_SSID) {
    return String(UDP_FALLBACK_CAMPUS_IP);
  }
  if (activeSsid == WIFI_PRIMARY_SSID) {
    return String(UDP_FALLBACK_HOME_IP);
  }
  return String(UDP_FALLBACK_HOME_IP);
}

void sendUdpDualPath(const char* payload) {
  size_t len = strlen(payload);
  IPAddress broadcastIp = getBroadcastIP();
  String fallbackIpStr = getFallbackUnicastIP();

  // 1. Dynamic Subnet Broadcast
  udpClient.beginPacket(broadcastIp, UDP_PORT);
  udpClient.write((const uint8_t*)payload, len);
  udpClient.endPacket();

  // 2. Direct Unicast Fallback to Workstation AM5
  IPAddress fallbackIp;
  if (fallbackIp.fromString(fallbackIpStr) && fallbackIp != broadcastIp) {
    udpClient.beginPacket(fallbackIp, UDP_PORT);
    udpClient.write((const uint8_t*)payload, len);
    udpClient.endPacket();
  }
}

// -----------------------------------------------------------------------------------
// HELPER: CALIBRATED ADC READING (mV)
// -----------------------------------------------------------------------------------
uint32_t readInstantSenseMv() {
#if BENCH_TEST_MODE
  return benchFailInjected ? 400 : 3214;
#else
  return analogReadMilliVolts(PIN_ADC_SENSE);
#endif
}

uint32_t getFilteredSenseMv() {
#if BENCH_TEST_MODE
  return (currentGridState == 1) ? 3214 : 400;
#else
  totalAdcMv -= adcMvReadings[filterIndex];
  uint32_t readingMv = analogReadMilliVolts(PIN_ADC_SENSE);
  adcMvReadings[filterIndex] = readingMv;
  totalAdcMv += readingMv;
  filterIndex = (filterIndex + 1) % FILTER_SAMPLES;
  return totalAdcMv / FILTER_SAMPLES;
#endif
}

// -----------------------------------------------------------------------------------
// HELPER: SERIAL DIAGNOSTICS & PROVISIONING
// -----------------------------------------------------------------------------------
void printDiagnostics() {
  int raw = analogRead(PIN_ADC_SENSE);
  uint32_t mv = analogReadMilliVolts(PIN_ADC_SENSE);
  Serial.println("\n--- [BCO-SENTRY DIAGNOSTICS] ---");
  Serial.printf("Bench Test Mode : %s\n", BENCH_TEST_MODE ? "TRUE (SIMULATED)" : "FALSE (LIVE GPIO 2)");
  Serial.printf("GPIO 2 ADC Raw  : %d / 4095\n", raw);
  Serial.printf("GPIO 2 Calib mV : %lu mV (%.3f V)\n", (unsigned long)mv, mv / 1000.0f);
  Serial.printf("Grid State      : %d (%s)\n", currentGridState, currentGridState == 1 ? "HEALTHY" : "MAINS_FAIL");
  Serial.printf("Wi-Fi Status    : %d (%s)\n", WiFi.status(), WiFi.status() == WL_CONNECTED ? "CONNECTED" : "DISCONNECTED");
  Serial.printf("SoftAP Beacon   : %s (%s)\n", softApActive ? "ACTIVE" : "INACTIVE", SOFTAP_BEACON_SSID);
  Serial.printf("Boot Reset      : %s\n", bootResetReason.c_str());
  Serial.printf("UDP Fallback    : %s:%d\n", getFallbackUnicastIP().c_str(), UDP_PORT);
  if (WiFi.status() == WL_CONNECTED) {
    Serial.printf("SSID / RSSI     : %s (%d dBm)\n", WiFi.SSID().c_str(), WiFi.RSSI());
    Serial.printf("Local IP / Mask : %s / %s\n", WiFi.localIP().toString().c_str(), WiFi.subnetMask().toString().c_str());
    Serial.printf("Gateway IP      : %s\n", WiFi.gatewayIP().toString().c_str());
    Serial.printf("UDP Broadcast   : %s:%d\n", getBroadcastIP().toString().c_str(), UDP_PORT);
  }
  Serial.println("Commands: 's'=status, 'n'=scan Wi-Fi, 'w:SSID,PASS'=save Wi-Fi, 'f:IP'=save fallback IP, 'c'=clear NVS");
  Serial.println("--------------------------------");
}

void startSoftApBeacon() {
  if (softApActive) {
    return;
  }
  WiFi.mode(WIFI_AP_STA);
  WiFi.setTxPower(WIFI_POWER_11dBm);
  bool ok = WiFi.softAP(SOFTAP_BEACON_SSID, nullptr, 1, 0, 1);
  if (ok) {
    softApActive = true;
    Serial.printf("[SOFTAP-BEACON] Activated '%s' (Mains OK while Router offline, AP IP=%s)\n",
                  SOFTAP_BEACON_SSID, WiFi.softAPIP().toString().c_str());
  } else {
    Serial.println("[SOFTAP-BEACON] Failed to start SoftAP beacon!");
  }
}

void stopSoftApBeacon(const char* reason) {
  if (!softApActive) {
    return;
  }
  WiFi.softAPdisconnect(true);
  WiFi.mode(WIFI_STA);
  WiFi.setTxPower(WIFI_POWER_11dBm);
  softApActive = false;
  Serial.printf("[SOFTAP-BEACON] Deactivated (%s).\n", reason);
}

void scanNetworks() {
  Serial.println("\n[Wi-Fi Scan] Pausing reconnect & scanning 2.4GHz networks...");
  WiFi.setAutoReconnect(false);
  WiFi.disconnect(true);
  delay(300);
  int n = WiFi.scanNetworks(false, true);
  Serial.printf("[Wi-Fi Scan] Scan return code / count: %d\n", n);
  if (n <= 0) {
    Serial.println("[Wi-Fi Scan] No networks found or scan failed.");
  } else {
    for (int i = 0; i < n; i++) {
      Serial.printf("  %2d: %-24s | %4d dBm | Ch %2d | Auth %d\n",
                    i + 1, WiFi.SSID(i).c_str(), WiFi.RSSI(i), WiFi.channel(i), WiFi.encryptionType(i));
    }
  }
  WiFi.scanDelete();
  WiFi.setAutoReconnect(true);
  String customSsid = prefs.getString("ssid", "");
  String customPass = prefs.getString("pass", "");
  if (customSsid.length() > 0) {
    WiFi.begin(customSsid.c_str(), customPass.c_str());
  }
}

void handleSerialCommands() {
  while (Serial.available() > 0) {
    char ch = (char)Serial.read();
    if (ch == '\r') {
      continue;
    }
    if (ch == '\n') {
      serialCmdBuffer.trim();
      if (serialCmdBuffer.length() == 0) {
        continue;
      }
      if (serialCmdBuffer.equalsIgnoreCase("s")) {
        printDiagnostics();
      } else if (serialCmdBuffer.equalsIgnoreCase("n")) {
        scanNetworks();
      } else if (serialCmdBuffer.startsWith("f:") || serialCmdBuffer.startsWith("F:")) {
        String ipStr = serialCmdBuffer.substring(2);
        ipStr.trim();
        IPAddress parsedIp;
        if (parsedIp.fromString(ipStr) && (uint32_t)parsedIp != 0) {
          String normalizedIp = parsedIp.toString();
          prefs.putString("fallback_ip", normalizedIp);
          Serial.printf("[NVS] Saved fallback_ip '%s'.\n", normalizedIp.c_str());
        } else {
          Serial.println("[ERR] Invalid IPv4. Format: f:<IP_DESKTOP> (non-zero IPv4)");
        }
      } else if (serialCmdBuffer.equalsIgnoreCase("f")) {
        benchFailInjected = true;
        Serial.println("[SERIAL] Forced bench fail state.");
      } else if (serialCmdBuffer.equalsIgnoreCase("r")) {
        benchFailInjected = false;
        Serial.println("[SERIAL] Restored bench healthy state.");
      } else if (serialCmdBuffer.equalsIgnoreCase("c")) {
        prefs.clear();
        Serial.println("[NVS] Cleared saved Wi-Fi credentials. Rebooting...");
        delay(300);
        ESP.restart();
      } else if (serialCmdBuffer.startsWith("w:") || serialCmdBuffer.startsWith("W:")) {
        String body = serialCmdBuffer.substring(2);
        int commaIdx = body.indexOf(',');
        if (commaIdx > 0) {
          String newSsid = body.substring(0, commaIdx);
          String newPass = body.substring(commaIdx + 1);
          newSsid.trim();
          newPass.trim();
          prefs.putString("ssid", newSsid);
          prefs.putString("pass", newPass);
          Serial.printf("[NVS] Saved Wi-Fi '%s'. Rebooting to connect...\n", newSsid.c_str());
          delay(300);
          ESP.restart();
        } else {
          Serial.println("[ERR] Format: w:SSID,PASSWORD");
        }
      }
      serialCmdBuffer = "";
    } else {
      if (serialCmdBuffer.length() < 128) {
        serialCmdBuffer += ch;
      }
      // Also handle single-character immediate triggers without newline
      if (serialCmdBuffer.length() == 1 && (ch == 's' || ch == 'S')) {
        printDiagnostics();
        serialCmdBuffer = "";
      } else if (serialCmdBuffer.length() == 1 && (ch == 'n' || ch == 'N')) {
        scanNetworks();
        serialCmdBuffer = "";
      }
    }
  }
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

  for (int burst = 0; burst < 3; burst++) {
    sendUdpDualPath(emergencyPayload);
    delay(2);
  }

  Serial.printf("[FAST-PATH-EMERGENCY] Burst 3x MAINS_FAIL sent! V_sense: %.3fV\n", vSense);
  digitalWrite(PIN_STATUS_LED, HIGH); // Alarm LED Off (Active-LOW)
}

const char* getResetReasonLabel(esp_reset_reason_t reason) {
  switch (reason) {
    case ESP_RST_POWERON:   return "POWERON";
    case ESP_RST_EXT:       return "EXT";
    case ESP_RST_SW:        return "SW";
    case ESP_RST_PANIC:     return "PANIC";
    case ESP_RST_INT_WDT:   return "INT_WDT";
    case ESP_RST_TASK_WDT:  return "TASK_WDT";
    case ESP_RST_WDT:       return "WDT";
    case ESP_RST_DEEPSLEEP: return "DEEPSLEEP";
    case ESP_RST_BROWNOUT:  return "BROWNOUT";
    case ESP_RST_SDIO:      return "SDIO";
    default:                return "UNKNOWN";
  }
}

uint32_t evaluateMainsFastPath() {
  uint32_t mvInstant = readInstantSenseMv();
  float vSenseInstant = mvInstant / 1000.0f;

  if (mvInstant < V_SENSE_DROP_MV) {
    if (softApActive) {
      stopSoftApBeacon("MAINS_DROP_DETECTED");
    }
    if (currentGridState == 1 || !emergencyBurstSent) {
      currentGridState = 0;
      emergencyBurstSent = true;
      if (WiFi.status() == WL_CONNECTED) {
        sendEmergencyMainsFailBurst(vSenseInstant, WiFi.RSSI());
      } else {
        Serial.printf("[MAINS-DROP-OFFLINE] V_sense=%.3fV < 2.00V while Wi-Fi disconnected.\n", vSenseInstant);
      }
    }
  } else if (mvInstant > V_SENSE_RECOVER_MV) {
    if (currentGridState == 0) {
      currentGridState = 1;
      emergencyBurstSent = false;
      Serial.println("[BCO-SENTRY] AC Mains Restored!");
    }
  }
  return mvInstant;
}

bool attemptFullChannelStaConnectNonBlocking(unsigned long timeoutMs) {
  unsigned long startMs = millis();
  String customSsid = prefs.getString("ssid", "");
  String customPass = prefs.getString("pass", "");

  if (customSsid.length() > 0) {
    Serial.printf("[BCO-SENTRY] Non-blocking STA reconnect to NVS '%s'...\n", customSsid.c_str());
    WiFi.begin(customSsid.c_str(), customPass.c_str(), 0, NULL, false);
    wifi_config_t conf;
    if (esp_wifi_get_config(WIFI_IF_STA, &conf) == ESP_OK) {
      conf.sta.threshold.authmode = WIFI_AUTH_WPA2_PSK;
      conf.sta.pmf_cfg.capable = false;
      conf.sta.pmf_cfg.required = false;
      esp_wifi_set_config(WIFI_IF_STA, &conf);
    }
    esp_wifi_connect();
    while (WiFi.status() != WL_CONNECTED && (millis() - startMs) < timeoutMs) {
      evaluateMainsFastPath();
      handleSerialCommands();
      delay(25);
    }
    return (WiFi.status() == WL_CONNECTED);
  }

  Serial.println("[BCO-SENTRY] Starting async multi-channel STA scan...");
  WiFi.scanDelete();
  int scanStart = WiFi.scanNetworks(true, true);
  if (scanStart == WIFI_SCAN_FAILED) {
    WiFi.scanDelete();
    Serial.println("[BCO-SENTRY] Async Wi-Fi scan failed to start.");
    return false;
  }

  int n = WIFI_SCAN_RUNNING;
  while ((millis() - startMs) < timeoutMs) {
    evaluateMainsFastPath();
    handleSerialCommands();
    n = WiFi.scanComplete();
    if (n != WIFI_SCAN_RUNNING) {
      break;
    }
    delay(25);
  }

  if (n <= 0) {
    WiFi.scanDelete();
    Serial.printf("[BCO-SENTRY] Async STA scan yielded %d APs.\n", n);
    return false;
  }

  const char* targetSsid = nullptr;
  const char* targetPass = nullptr;
  int bestRssi = -999;
  bool primaryEnabled = (strcmp(WIFI_PRIMARY_PASS, "CHANGE_ME_WIFI_PASSWORD") != 0);

  for (int i = 0; i < n; i++) {
    String foundSsid = WiFi.SSID(i);
    int rssi = WiFi.RSSI(i);
    if (primaryEnabled && foundSsid == WIFI_PRIMARY_SSID && rssi > bestRssi) {
      bestRssi = rssi;
      targetSsid = WIFI_PRIMARY_SSID;
      targetPass = WIFI_PRIMARY_PASS;
    } else if (foundSsid == WIFI_SECONDARY_SSID && rssi > bestRssi) {
      bestRssi = rssi;
      targetSsid = WIFI_SECONDARY_SSID;
      targetPass = WIFI_SECONDARY_PASS;
    }
  }
  WiFi.scanDelete();

  if (targetSsid == nullptr) {
    Serial.println("[BCO-SENTRY] No configured SSID found across scanned channels.");
    return false;
  }

  Serial.printf("[BCO-SENTRY] Connecting to '%s' (RSSI %d dBm)...\n", targetSsid, bestRssi);
  WiFi.begin(targetSsid, targetPass);
  while (WiFi.status() != WL_CONNECTED && (millis() - startMs) < timeoutMs) {
    evaluateMainsFastPath();
    handleSerialCommands();
    delay(25);
  }
  WiFi.scanDelete();
  return (WiFi.status() == WL_CONNECTED);
}

// -----------------------------------------------------------------------------------
// SETUP INITIALIZATION
// -----------------------------------------------------------------------------------
void setup() {
  Serial.begin(115200);
  delay(300);
  bootResetReason = String(getResetReasonLabel(esp_reset_reason()));
  Serial.printf("\n[BCO-SENTRY] Initializing ESP32-C3 Sentry Node v1.2 (reset_reason=%s)...\n", bootResetReason.c_str());

  pinMode(PIN_STATUS_LED, OUTPUT);
  digitalWrite(PIN_STATUS_LED, HIGH); // LED Off initially (Active-LOW on SuperMini)

  // Configure ADC1_CH2 (GPIO 2) with 12-bit resolution and 11dB attenuation
  analogReadResolution(12);
  analogSetPinAttenuation(PIN_ADC_SENSE, ADC_11db);

  // Prime the moving average buffer
  for (int i = 0; i < FILTER_SAMPLES; i++) {
    adcMvReadings[i] = analogReadMilliVolts(PIN_ADC_SENSE);
    totalAdcMv += adcMvReadings[i];
    delay(5);
  }

  // Initialize NVS Wi-Fi credentials + WiFiMulti
  prefs.begin("bco_wifi", false);
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.setTxPower(WIFI_POWER_11dBm); // Balanced SuperMini RF power (avoids 20dBm brownout while keeping strong TX)
  WiFi.setAutoReconnect(true);

  WiFi.onEvent([](WiFiEvent_t event, WiFiEventInfo_t info) {
    if (event == ARDUINO_EVENT_WIFI_STA_START) {
      WiFi.setTxPower(WIFI_POWER_11dBm);
    } else if (event == ARDUINO_EVENT_WIFI_STA_DISCONNECTED) {
      Serial.printf("[Wi-Fi Event] Disconnected. Reason: %d\n", info.wifi_sta_disconnected.reason);
    } else if (event == ARDUINO_EVENT_WIFI_STA_CONNECTED) {
      Serial.println("[Wi-Fi Event] Associated with AP!");
    } else if (event == ARDUINO_EVENT_WIFI_STA_GOT_IP) {
      Serial.printf("[Wi-Fi Event] Got IP: %s\n", IPAddress(info.got_ip.ip_info.ip.addr).toString().c_str());
    }
  });

  String customSsid = prefs.getString("ssid", "");
  String customPass = prefs.getString("pass", "");
  if (customSsid.length() > 0) {
    wifiMulti.addAP(customSsid.c_str(), customPass.c_str());
    Serial.printf("[BCO-SENTRY] Registered NVS Wi-Fi AP: '%s'\n", customSsid.c_str());
  }

  if (strcmp(WIFI_PRIMARY_PASS, "CHANGE_ME_WIFI_PASSWORD") != 0) {
    wifiMulti.addAP(WIFI_PRIMARY_SSID, WIFI_PRIMARY_PASS);
  }
  wifiMulti.addAP(WIFI_SECONDARY_SSID, WIFI_SECONDARY_PASS);

  if (customSsid.length() > 0) {
    Serial.printf("[BCO-SENTRY] Connecting directly to NVS Wi-Fi '%s' (TX=11dBm, PMF off)...\n", customSsid.c_str());
    WiFi.begin(customSsid.c_str(), customPass.c_str(), 0, NULL, false);
    wifi_config_t conf;
    if (esp_wifi_get_config(WIFI_IF_STA, &conf) == ESP_OK) {
      conf.sta.threshold.authmode = WIFI_AUTH_WPA2_PSK;
      conf.sta.pmf_cfg.capable = false;
      conf.sta.pmf_cfg.required = false;
      esp_wifi_set_config(WIFI_IF_STA, &conf);
    }
    esp_wifi_connect();
  } else {
    Serial.println("[BCO-SENTRY] Starting non-blocking multi-channel STA scan/connect...");
    attemptFullChannelStaConnectNonBlocking(STA_FULL_SCAN_TIMEOUT_MS);
  }
  printDiagnostics();
}

// -----------------------------------------------------------------------------------
// MAIN EXECUTION LOOP
// -----------------------------------------------------------------------------------
void loop() {
  unsigned long currentMillis = millis();

  // Always process serial commands even when Wi-Fi is disconnected
  handleSerialCommands();

  // 1. Always sense AC grid state on every loop cycle (even if Wi-Fi is disconnected)
  uint32_t mvInstant = evaluateMainsFastPath();

  // 2. Check Wi-Fi Connection State & SoftAP Alive Beacon (Anti-False-Positive Router Mati)
  if (WiFi.status() != WL_CONNECTED) {
    if (wifiDisconnectedSince == 0) {
      wifiDisconnectedSince = currentMillis;
    }
    unsigned long discDuration = currentMillis - wifiDisconnectedSince;

    // Activate SoftAP beacon once disconnected >= 1.5s AND Mains healthy (>= 2.20V)
    if (!softApActive && discDuration >= SOFTAP_ACTIVATION_DELAY_MS && mvInstant >= V_SENSE_RECOVER_MV) {
      startSoftApBeacon();
    }

    // Reconnect attempt interval >= 15s; pause SoftAP every FULL_SCAN_RETRY_EVERY_N cycles (60s) if 0 SoftAP clients
    if (currentMillis - lastWifiCheckMillis >= WIFI_RETRY_INTERVAL_MS) {
      lastWifiCheckMillis = currentMillis;
      wifiRetryCount++;
      String customSsid = prefs.getString("ssid", "");
      if (softApActive) {
        if ((wifiRetryCount % FULL_SCAN_RETRY_EVERY_N) == 0) {
          uint8_t clientCount = WiFi.softAPgetStationNum();
          if (clientCount == 0) {
            Serial.printf("[BCO-SENTRY] Retry #%u: pausing SoftAP for %ums non-blocking full-channel STA scan...\n",
                          wifiRetryCount, STA_FULL_SCAN_TIMEOUT_MS);
            stopSoftApBeacon("FULL_CHANNEL_STA_SCAN");
            delay(SOFTAP_PAUSE_SETTLE_MS);
            WiFi.mode(WIFI_STA);
            WiFi.setTxPower(WIFI_POWER_11dBm);
            bool reconnected = attemptFullChannelStaConnectNonBlocking(STA_FULL_SCAN_TIMEOUT_MS);
            if (!reconnected && readInstantSenseMv() >= V_SENSE_RECOVER_MV) {
              startSoftApBeacon();
            }
          } else {
            Serial.printf("[BCO-SENTRY] Retry #%u: %u SoftAP client(s) connected; skipping pause, passive esp_wifi_connect().\n",
                          wifiRetryCount, clientCount);
            esp_wifi_connect();
          }
        } else {
          Serial.printf("[BCO-SENTRY] SoftAP beacon active; gentle STA reconnect attempt #%u...\n", wifiRetryCount);
          esp_wifi_connect();
        }
      } else if (customSsid.length() == 0 || wifiRetryCount >= 2) {
        Serial.println("[BCO-SENTRY] Retrying Wi-Fi via non-blocking full-channel scan...");
        attemptFullChannelStaConnectNonBlocking(STA_FULL_SCAN_TIMEOUT_MS);
      } else {
        Serial.printf("[BCO-SENTRY] Waiting for '%s' (status=%d)...\n", customSsid.c_str(), WiFi.status());
      }
    }

    if (currentMillis - lastLedBlinkMillis >= 100) {
      lastLedBlinkMillis = currentMillis;
      ledState = !ledState;
      digitalWrite(PIN_STATUS_LED, ledState); // Rapid flashing when disconnected
    }
    return;
  }

  wifiDisconnectedSince = 0;
  wifiRetryCount = 0;
  if (softApActive) {
    stopSoftApBeacon("WIFI_RECONNECTED");
  }

  if (!udpStarted) {
    udpClient.begin(UDP_PORT);
    udpStarted = true;
  }

  // 3. ROUTINE TELEMETRY (4Hz, Every 250 ms when Mains Healthy)
  if (currentMillis - lastHeartbeatMillis >= HEARTBEAT_INTERVAL) {
    lastHeartbeatMillis = currentMillis;

    uint32_t filteredMv = getFilteredSenseMv();
    float vSenseRoutine = filteredMv / 1000.0f;
    int rssi = WiFi.RSSI();

    if (currentGridState == 1) {
      char routinePayload[256];
      uint32_t seqToSend = packetSequence++;
      if (seqToSend == 0) {
        snprintf(
          routinePayload,
          sizeof(routinePayload),
          "{\"node\": \"BCO_SENTRY_HW\", \"seq\": %u, \"grid_state\": 1, \"v_sense\": %.3f, \"rssi\": %d, \"uptime_ms\": %lu, \"reset_reason\": \"%s\"}",
          seqToSend,
          vSenseRoutine,
          rssi,
          currentMillis,
          bootResetReason.c_str()
        );
      } else {
        snprintf(
          routinePayload,
          sizeof(routinePayload),
          "{\"node\": \"BCO_SENTRY_HW\", \"seq\": %u, \"grid_state\": 1, \"v_sense\": %.3f, \"rssi\": %d, \"uptime_ms\": %lu}",
          seqToSend,
          vSenseRoutine,
          rssi,
          currentMillis
        );
      }

      sendUdpDualPath(routinePayload);

      // Toggle status LED on each routine heartbeat
      ledState = !ledState;
      digitalWrite(PIN_STATUS_LED, ledState);
    }
  }
}
