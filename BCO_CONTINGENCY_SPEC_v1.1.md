# Blackout Contingency Orchestrator (BCO) — System Specification v1.1

> **System Designation**: PRISM BCO Subsystem  
> **Target Workstation**: AM5 (`GOLDENRATIO1618`) — AMD Ryzen 5 8600G | 32GB DDR5 | RTX 3050 6GB  
> **Status**: APPROVED / ACTIVE (REFACTORED HARDWARE & MULTI-PATH ORCHESTRATION SIGN-OFF)  
> **Version**: 1.1.0  
> **Release Date**: 2026-10-31  

---

## 1. Executive Summary & Objective

Blackout Contingency Orchestrator (BCO) v1.1 adalah sistem mitigasi pemadaman listrik mandiri (*autonomous blackout mitigation*) berkecepatan tinggi yang dirancang untuk melindungi integritas data, status dokumen Office (Word, Excel, dan PowerPoint) yang sedang disunting, dan kesinambungan eksekusi kuantitatif pada workstation AM5.

Ketika terjadi pemadaman listrik seketika (mains power outage):
1. UPS stasiun kerja hanya memiliki cadangan daya baterai terbatas.
2. Router jaringan lokal (`192.168.1.1`) mati secara instan atau sensor deteksi listrik eksternal (*mains sensing module*) berhenti memancarkan paket denyut jantung (*heartbeat datagram*).
3. Pada v1.1, modul perangkat keras Sentry mendeteksi keruntuhan tegangan pra-dioda (*pre-diode voltage collapse*) dan seketika menyiarkan rentetan 3x paket darurat `MAINS_FAIL` via jalur pintas (*fast-path*).
4. BCO Daemon mengeksekusi pohon keputusan 3-jalur (Jalur A: Paket Cepat Darurat, Jalur B: Kegagalan Ganda Jaringan, Jalur C: Timeout Cadangan Bertahap > 5.0 detik).
5. Orkestrator memulai protokol penyelamatan data bertahap, membunyikan alarm suara SAPI, menyimpan otomatis dokumen Word, Excel, dan PowerPoint yang terbuka via COM interop, mengamankan terminal perdagangan (`terminal64.exe`), melindungi IDE/Agent (`Antigravity.exe`, `Gemini.exe`), mematikan proses berbeban berat non-esensial, dan mengeksekusi penutupan sistem secara anggun (*graceful OS shutdown*).

---

## 2. Arsitektur Sistem & Alur Kontingensi v1.1

```mermaid
flowchart TD
    subgraph SENSOR_PLANE [Sensor & Network Plane v1.1]
        A["AC Mains Power Grid"] -->|Power Outage| B["ESP32-C3 Pre-D1 Fast Sense"]
        B -->|Instant Drop V_sense < 2.0V| B1["Burst 3x UDP MAINS_FAIL Packet"]
        B -.->|Holdup Power Exhausted| B2["Dead Man's Switch (Silent UDP)"]
        A -->|Power Loss| D["Home Gateway (192.168.1.1)"]
        D -.->|ICMP/Socket Timeout| E["Gateway Link Watcher"]
    end

    subgraph ORCHESTRATOR [BCO Daemon Engine v1.1]
        B1 -->|Path A: Fast Path| F["Tri-Path Decision Evaluator"]
        B2 --> F
        E --> F
        F -->|Path A: MAINS_FAIL Packet| G["State: PRE_ALERT (Countdown 10s)"]
        F -->|Path B: UDP Lost > 750ms AND GW Down| G
        F -->|Path C: UDP Lost > 5.0s AND GW Up| G
        G --> H["SAPI.SpVoice Audio Alarm & GUI Modal"]
        G --> I{"Power Restored / User Abort?"}
        I -->|Yes| J["Cancel Contingency & Log Audit"]
        I -->|No / Timeout 0s| K["State: CONTINGENCY_TRIGGERED"]
        K --> L["COM Interop: Word, Excel & PowerPoint Auto-Save"]
        K --> M["Process Whitelist Enforcement (Antigravity & Gemini Protected)"]
        M --> N["Flush Logs to C:\\Contingency_Backup\\Logs"]
        N --> O{"DRY_RUN == True?"}
        O -->|Yes| P["Simulated Complete (Shutdown Skipped)"]
        O -->|No| Q["Windows OS Graceful Shutdown (shutdown /s /f /t 0)"]
    end
```

---

## 3. Komponen Arsitektur Spesifikasi v1.1

### 3.1 Hardware Sensor & Firmware Layer (`firmware/`)
- **Mikrokontroler**: ESP32-C3 SuperMini (Socket DIP-16, Pitch 2.54 mm).
- **Power Sensing**: Diberi daya langsung dari adaptor AC PLN non-UPS via terminal blok baut `KF301-2P`.
- **Atenuasi ADC**: GPIO 2 (ADC1_CH2) disetel dengan atenuasi 11dB (`analogSetPinAttenuation(PIN_ADC_SENSE, ADC_11db)`).
- **Deteksi Cepat (Fast-Path Drop)**: Pada setiap siklus `loop()`, ADC dibaca instan. Jika $V_{\text{sense}} < 2.0\text{V}$ (ADC mentah $< 2480$), modul seketika menyiarkan burst 3x paket darurat `MAINS_FAIL` tanpa menunggu interval 250 ms.
- **Format Telemetri**:
  * Rutin (4Hz):
    ```json
    {"node": "BCO_SENTRY_HW", "seq": 105, "grid_state": 1, "v_sense": 3.214, "rssi": -55, "uptime_ms": 60000}
    ```
  * Darurat (Burst 3x):
    ```json
    {"node": "BCO_SENTRY_HW", "status": "MAINS_FAIL", "v_sense": 1.450, "rssi": -58, "uptime_ms": 60250}
    ```

### 3.2 Workstation Orchestrator Layer (`src/`)
- **Modul `bco_daemon.py`**:
  - `_udp_listener_worker`: Mengurai payload JSON secara tangguh. Menangani muatan malformed tanpa henti (*zero-crash*). Jika muatan memuat status `MAINS_FAIL` atau `grid_state == 0`, seketika memicu mitigasi via Jalur A.
  - Pohon Keputusan 3-Jalur (`evaluate_decision_tree`):
    * **Jalur A**: Paket cepat darurat `MAINS_FAIL`.
    * **Jalur B**: Paket denyut jantung hilang $> 750\text{ ms}$ DAN router tidak merespons ping.
    * **Jalur C**: Paket denyut jantung hilang $> 5.0\text{ detik}$, mitigasi dipicu otomatis meskipun router masih merespons ping.
- **Modul `office_rescue.py`**:
  - Word (`rescue_word_documents`), Excel (`rescue_excel_documents`), dan PowerPoint (`rescue_powerpoint_documents`).
  - PowerPoint interop: Mengakses `PowerPoint.Application`, mengatur `DisplayAlerts = 1` (`ppAlertsNone`), menyimpan presentasi tanpa nama ke `C:\Contingency_Backup\PPT_Rescue_YYYYMMDD_HHMMSS_{idx}.pptx`, dan menutup presentasi secara bersih.
- **Modul `process_manager.py` & `config/whitelist.json`**:
  - Whitelist melindungi `Antigravity.exe` dan `Gemini.exe` di samping sistem operasi inti, driver GPU NVIDIA/AMD, dan terminal trading `terminal64.exe`.

---

## 4. Parameter Rekayasa Perangkat Keras v1.1

### 4.A Pembagi Tegangan Pre-Diode & Isolasi 3.3V-GND
- **Sadapan Pre-Diode**: Kaki atas $R_1$ terhubung langsung ke anoda $D_1$ / terminal masukan mentah adaptor ($V_{in} = 5.00\text{ VDC}$). Begitu listrik PLN mati, $V_{\text{sense}}$ jatuh seketika ke $0.00\text{ VDC}$ tanpa terhambat oleh muatan elco $C_1$.
- **Nilai Resistor**:
  - $R_1 = 10\text{ k}\Omega$ (1% Metal Film, 1/4W).
  - $R_2 = 18\text{ k}\Omega$ (1% Metal Film, 1/4W).
  - Rasio Pembagi: $\alpha = \frac{18}{10 + 18} = \mathbf{0.6429}$.
  - Tegangan ADC Nominal: $V_{ADC} = 5.00\text{ V} \times 0.6429 = \mathbf{3.214\text{ VDC}}$ (Headroom $86\text{ mV}$ ke 3.30V).
- **Proteksi Clamping $D_2$ (1N4148)**:
  - Dipindahkan ke kolom **X13**: Anoda di **(X13, Y3)** dan Katoda di **(X13, Y4)** menancap langsung ke soket Pin 3 MCU (3.3V).
  - Jembatan timah Trace 4 dihapus total. Pad **(X12, Y4)** adalah Pin 2 GND murni ($0.00\text{ }\Omega$ ke Common GND).
- **Filter Low-Pass**:
  - $C_3 = 100\text{ nF}$ MLCC keramik paralel dengan $R_2$.
  - $R_{th} \approx 6.429\text{ k}\Omega \implies f_c \approx \mathbf{247.6\text{ Hz}}$.

### 4.B Dimensi Mekanikal & Protokol Pemotongan Papan
- **Papan FR4 Standar**: Basis 5x7 cm ($70 \times 50\text{ mm}$), area aktif 19 kolom x 11 baris ($48.26 \times 27.94\text{ mm}$) dipusatkan di $(X_{10}, Y_6)$.
- **Garis Acuan Potong (Cutting Guide)**: Garis putus-putus amber berukuran $50.0 \times 30.0\text{ mm}$ untuk pemotongan rapi pasca-pengujian agar pas sempurna ke dalam rongga kotak ABS X5 ($60 \times 36 \times 25\text{ mm}$).

---

## 5. Matriks Verifikasi & Kepatuhan Uji

| Komponen / Skenario | Target Kriteria | Hasil Verifikasi | Status |
|:---|:---|:---|:---:|
| **Schemdraw Generator** | Pre-Diode R1, V_ADC = 3.214V | Asersi lulus, Vektor & PNG 300 DPI tersimpan | **PASS** |
| **KiCad 10 Schematic** | Pin 6 ADC connected, stub removed, no_connect on unused pins | KiCad CLI ERC: **0 Errors, 0 Warnings** | **PASS** |
| **Firmware ESP32-C3** | 11dB attenuation, Fast-path drop burst 3x, JSON v1.1 telemetry | Syntax valid, non-blocking burst active | **PASS** |
| **Daemon & COM Rescue** | 3-path decision tree, PowerPoint COM rescue, Whitelist updated | 19 Unit Test lulus 100% | **PASS** |
| **End-to-End Simulation** | `python src/bco_daemon.py --simulate-blackout --quick` | GUI Countdown OK, Rescue OK, Audit JSON generated, Shutdown skipped | **PASS** |
