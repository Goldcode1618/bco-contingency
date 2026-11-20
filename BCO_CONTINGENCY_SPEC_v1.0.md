# Blackout Contingency Orchestrator (BCO) — System Specification v1.0

> **System Designation**: PRISM BCO Subsystem  
> **Target Workstation**: AM5 (`GOLDENRATIO1618`) — AMD Ryzen 5 8600G | 32GB DDR5 | RTX 3050 6GB  
> **Status**: APPROVED / ACTIVE (HARDWARE SIGN-OFF COMPLETE)  
> **Version**: 1.0.0  
> **Release Date**: 2026-10-31  

---

## 1. Executive Summary & Objective

Blackout Contingency Orchestrator (BCO) adalah sistem mitigasi pemadaman listrik mandiri (*autonomous blackout mitigation*) berkecepatan tinggi yang dirancang untuk melindungi integritas data, status dokumen Office yang sedang disunting, dan kesinambungan eksekusi kuantitatif pada workstation AM5.

Ketika terjadi pemadaman listrik seketika (mains power outage):
1. UPS stasiun kerja hanya memiliki cadangan daya baterai terbatas.
2. Router jaringan lokal (`192.168.1.1`) mati secara instan atau sensor deteksi listrik eksternal (*mains sensing module*) berhenti memancarkan paket denyut jantung (*heartbeat datagram*).
3. BCO pada workstation mendeteksi anomali dalam waktu $\le 750$ ms, memulai protokol penyelamatan data bertahap, membunyikan alarm suara SAPI, menyimpan otomatis dokumen Word/Excel yang terbuka via COM interop, mengamankan terminal perdagangan (`terminal64.exe`), mematikan proses berbeban berat non-esensial, dan mengeksekusi penutupan sistem secara anggun (*graceful OS shutdown*).

---

## 2. Arsitektur Sistem & Alur Kontingensi

```mermaid
flowchart TD
    subgraph SENSOR_PLANE [Sensor & Network Plane]
        A["AC Mains Power Grid"] -->|Power Outage| B["ESP Hardware Sensor"]
        B -.->|Stops UDP Pulse (Port 50505)| C["Workstation UDP Listener"]
        A -->|Power Loss| D["Home Gateway (192.168.1.1)"]
        D -.->|ICMP/Socket Timeout| E["Gateway Link Watcher"]
    end

    subgraph ORCHESTRATOR [BCO Daemon Engine]
        C --> F{"Dual Trigger Evaluator"}
        E --> F
        F -->|Heartbeat Lost > 750ms| G["State: PRE_ALERT (Countdown 10s)"]
        G --> H["SAPI.SpVoice Audio Alarm"]
        G --> I{"Power Restored?"}
        I -->|Yes| J["Cancel Contingency & Log"]
        I -->|No / Timeout 0s| K["State: CONTINGENCY_TRIGGERED"]
        K --> L["COM Interop: Word & Excel Auto-Save"]
        L --> M["Process Whitelist Enforcement (Kill Non-Whitelisted)"]
        M --> N["Flush Logs to C:\\Contingency_Backup\\Logs"]
        N --> O{"DRY_RUN == True?"}
        O -->|Yes| P["Simulated Complete (No Shutdown)"]
        O -->|No| Q["Windows OS Graceful Shutdown (shutdown /s /t 0)"]
    end
```

---

## 3. Komponen Arsitektur Spesifikasi

### 3.1 Hardware Sensor & Firmware Layer (`firmware/`)
- **Mikrokontroler**: ESP32-C3 SuperMini (Socket DIP-16, Pitch 2.54 mm).
- **Power Sensing**: Diberi daya langsung dari adaptor AC PLN non-UPS via terminal blok baut `KF301-2P`.
- **Transmisi Sinyal**: Memancarkan paket UDP broadcast atau unicast ke workstation (`192.168.1.255:50505` / `192.168.1.2:50505`) setiap 250 ms (4Hz):
  ```json
  {"device": "BCO-SENTRY-ESP32C3", "status": "MAINS_OK", "v_sense": 2.00, "adc_gpio2": 3276, "uptime_ms": 128450, "seq": 642}
  ```
- **Kondisi Blackout (Dead Man's Switch)**: Begitu listrik AC padam, kapasitor $C_1 = 100\mu\text{F}$ habis dalam waktu $\approx 0.58\text{ ms}$, sensor kehilangan daya total, dan seketika berhenti memancarkan paket datagram.

### 3.2 Network Layer & Gateway Monitor
- **Default Gateway IP**: `192.168.1.1` (Router Wi-Fi).
- **Protokol Polling**: Soket TCP non-blocking cepat ke port router atau ICMP echo berfrekuensi tinggi (interval 250 ms).
- **Evaluasi Dual-Link**: Jika paket UDP port 50505 hilang $\ge 750$ ms (3 paket berturut-turut) DAN router `192.168.1.1` tidak merespons ping, status *Power Failure* dinyatakan valid 100% (mencegah *false positive* akibat gangguan Wi-Fi sesaat).

### 3.3 Workstation Orchestrator Layer (`src/`)
- **Modul `bco_daemon.py`**:
  - Berjalan sebagai *background service* hemat sumber daya (RAM < 50 MB, CPU < 1%).
  - Menerapkan *state machine*: `IDLE` $\rightarrow$ `MONITORING` $\rightarrow$ `PRE_ALERT` $\rightarrow$ `AUTO_SAVE` $\rightarrow$ `KILL_UNAPPROVED` $\rightarrow$ `SHUTDOWN`.
- **Modul `office_rescue.py`**:
  - Mengakses `win32com.client.Dispatch("Word.Application")` dan `Excel.Application`.
  - Mengiterasi seluruh dokumen terbuka: jika `doc.Saved == False`, simpan otomatis ke `C:\Contingency_Backup\AutoSave_[DocName]_[Timestamp]` lalu tutup dokumen secara bersih (`doc.Close()`).
- **Modul `process_manager.py`**:
  - Membaca konfigurasi `config/whitelist.json`.
  - Melindungi seluruh proses inti Windows, driver GPU NVIDIA/AMD, dan proses esensial seperti `terminal64.exe` (MetaTrader trading terminal), `python.exe`, `powershell.exe`, dan `GoogleDriveFS.exe`.
  - Menghentikan proses berat non-esensial (misalnya browser, render engine, game) untuk meminimalkan beban discharge baterai UPS.

---

## 4. Parameter Rekayasa Perangkat Keras & Konfigurasi Standar

### 4.A Pembagi Tegangan Sensor Grid & Proteksi Sirkuit ADC
- **Titik Sadapan Sensor**: Dihubungkan ke rel masukan mentah **`+5V_RAW`** (sebelum dioda proteksi $D_1$ 1N5819) agar saat daya padam, tegangan pembagi langsung jatuh seketika ke $0.00\text{ V}$ tanpa tertahan oleh muatan kapasitor elco $C_1$.
- **Nilai Resistor Pembagi**:
  - Lengan Atas ($R_1$): $15\text{ k}\Omega$ (1% Metal Film, 1/4W).
  - Lengan Bawah ($R_2$): $10\text{ k}\Omega$ (1% Metal Film, 1/4W).
  - Rasio Pembagi: $\alpha = \frac{R_2}{R_1 + R_2} = \frac{10}{15 + 10} = \mathbf{0.4000}$.
- **Tegangan Pembacaan Linear ADC**:
  - Kondisi PLN Hidup ($5.00\text{ VDC}$): $V_{\text{sense}} = 5.00\text{ V} \times 0.400 = \mathbf{2.00\text{ VDC}}$ (ADC mentah $\approx 3276$ counts pada resolusi 12-bit). Berada persis di tengah rentang linear terbaik ADC ESP32-C3 (atenuasi 11dB, $150\text{ mV} - 2450\text{ mV}$) sehingga **100% bebas saturasi**.
  - Kondisi PLN Padam: $V_{\text{sense}} = \mathbf{0.00\text{ VDC}}$ (respons jatuh instan $< 1\text{ ms}$).
- **Filter Derau (Low-Pass Filter)**:
  - Kapasitor $C_3 = 100\text{ nF}$ MLCC keramik paralel dengan $R_2$.
  - Resistansi Thevenin: $R_{th} = 15\text{ k}\Omega \parallel 10\text{ k}\Omega = 6.0\text{ k}\Omega \implies f_c = \frac{1}{2\pi \times 6000 \times 100 \times 10^{-9}} \approx \mathbf{265.3\text{ Hz}}$.
  - Meredam dengung ripple 50/100 Hz dan interferensi switching RF Wi-Fi.
- **Proteksi Tegangan Lebih (Clamping Diode)**:
  - Dioda $D_2$ 1N4148 menghubungkan anoda ke pin `GPIO 2` dan katoda ke rel `3V3` ESP32-C3. Menjepit kelebihan tegangan transient $> 3.9\text{ V}$ ($3.3\text{ V} + 0.6\text{ V}$) ke rel 3.3V guna memproteksi gerbang CMOS mikroprosesor.

### 4.B Bill of Materials (BOM) & Dimensi Mekanikal Enclosure
- **Resistor Pasif (1/4W 1% Metal Film)**:
  - $R_1$: $15\text{ k}\Omega$ (Lengan atas pembagi tegangan)
  - $R_2$: $10\text{ k}\Omega$ (Lengan bawah pembagi tegangan)
  - $R_{\text{LED}}$: $1\text{ k}\Omega$ (Pembatas arus LED indikator hijau 3mm)
- **Kapasitor**:
  - $C_1$: $100\mu\text{F}\text{ 16V}$ Aluminium Radial (Bulk decoupling, $t_{holdup} \approx 0.58\text{ ms}$)
  - $C_2$: $100\text{ nF}$ Keramik MLCC (Bypass rel daya +5V)
  - $C_3$: $100\text{ nF}$ Keramik MLCC (Filter frekuensi rendah ADC)
- **Semikonduktor & Konektor**:
  - $D_1$: 1N5819 Schottky 40V 1A ($V_F \approx 0.35\text{ V}$)
  - $D_2$: 1N4148 Fast Switching 100V 150mA (Clamping)
  - $\text{LED}_1$: LED Radial 3mm Hijau (Indikator daya AC)
  - $J_1$: Terminal Blok Baut `KF301-2P` (Pitch 5.08 mm)
  - $\text{HDR}_{1-2}$: Female Header 1x8 Pitch 2.54 mm (Dudukan socket ESP32-C3)
- **Spesifikasi Dimensi Mekanikal Perfboard & Enclosure**:
  - **Opsi A (Utama / Cut-to-Fit Kotak X5)**: Papan FR4 dipotong menjadi ukuran **$48.0 \times 28.0\text{ mm}$** ($19 \times 11$ lubang matriks) dengan chamfer sudut $2.0 \times 2.0\text{ mm}$ ($45^\circ$) untuk membersihkan tiang baut penutup kotak ABS X5 ($60.0 \times 36.0 \times 25.0\text{ mm}$).
  - **Opsi B (Alternatif Eksperimental)**: Papan FR4 utuh $50 \times 70\text{ mm}$ di dalam kotak ABS X6 ($75.0 \times 54.0 \times 27.0\text{ mm}$).
  - **Pengeboran Casing (Dual-Access)**: Bukaan kiri lubang bor bulat $\varnothing 5.5\text{ mm}$ (kabel DC KF301-2P), bukaan kanan slot $10.0 \times 4.0\text{ mm}$ (port USB-C), dan lubang intip LED atas $\varnothing 3.2\text{ mm}$.
  - **Ruang Bebas Vertikal (Z-Axis Clearance)**: Tinggi tumpukan total modul di atas socket adalah $13.7\text{ mm}$ di dalam rongga bersih $20.0\text{ mm}$, menyisakan margin ruang bebas vertikal aman sebesar **$+6.3\text{ mm}$**.

### 4.C Dokumentasi Paket Rekayasa & CAD Terpadu
Seluruh berkas gambar teknik vektor, cetak biru CAD, dan panduan perakitan terstandar disimpan secara persisten di subdirektori:
- **Folder Master**: [`cad_and_wiring/`](file:///C:/Antigravity/BCO-CONTINGENCY/cad_and_wiring/)
- **Panduan Master Netlist & Assembly**: [`BCO_CAD_AND_WIRING_MASTER.md`](file:///C:/Antigravity/BCO-CONTINGENCY/cad_and_wiring/BCO_CAD_AND_WIRING_MASTER.md)
- **Lembar 1 (Skematik IEC/IEEE)**: [`BCO_SCHEMATIC_v1.0.svg`](file:///C:/Antigravity/BCO-CONTINGENCY/cad_and_wiring/schematics/BCO_SCHEMATIC_v1.0.svg) & [`BCO_SCHEMATIC_v1.0.pdf`](file:///C:/Antigravity/BCO-CONTINGENCY/cad_and_wiring/schematics/BCO_SCHEMATIC_v1.0.pdf)
- **Lembar 2 (Tata Letak Perfboard & Jalur Solder)**: [`BCO_PERFBOARD_LAYOUT_v1.0.svg`](file:///C:/Antigravity/BCO-CONTINGENCY/cad_and_wiring/board_layout/BCO_PERFBOARD_LAYOUT_v1.0.svg) & [`BCO_PERFBOARD_LAYOUT_v1.png`](file:///C:/Antigravity/BCO-CONTINGENCY/cad_and_wiring/board_layout/BCO_PERFBOARD_LAYOUT_v1.png)
- **Lembar 3 (Topologi Sistem & Wiring Jaringan)**: [`BCO_SYSTEM_TOPOLOGY_v1.0.svg`](file:///C:/Antigravity/BCO-CONTINGENCY/cad_and_wiring/schematics/BCO_SYSTEM_TOPOLOGY_v1.0.svg)
- **Lembar 4 (CAD Enclosure & Pola Pengeboran)**: [`BCO_ENCLOSURE_CAD_v1.0.svg`](file:///C:/Antigravity/BCO-CONTINGENCY/cad_and_wiring/enclosure_cad/BCO_ENCLOSURE_CAD_v1.0.svg) & [`BCO_ENCLOSURE_CAD_v1.dxf`](file:///C:/Antigravity/BCO-CONTINGENCY/cad_and_wiring/enclosure_cad/BCO_ENCLOSURE_CAD_v1.dxf)

### 4.D Parameter Konfigurasi Perangkat Lunak (`config/orchestrator_config.json`)
```json
{
  "dry_run": true,
  "udp_port": 50505,
  "gateway_ip": "192.168.1.1",
  "heartbeat_timeout_ms": 750,
  "countdown_seconds": 10,
  "backup_dir": "C:\\Contingency_Backup"
}
```

---

## 5. Protokol Keselamatan & Verifikasi Integritas

1. **Dry-Run Enforcement**: Parameter `"dry_run": true` wajib aktif secara default pada tahap pengembangan dan audit awal. Penutupan sistem nyata (`shutdown /s /f /t 0`) hanya diaktifkan setelah melewati validasi skenario end-to-end.
2. **Pencatatan Audit**: Setiap siklus verifikasi dan pemicu anomali wajib dicatat secara persisten ke `C:\Contingency_Backup\Logs\bco_contingency.log` dengan penanda waktu WIB (UTC+7).
3. **Preservasi Trading Terminal**: Proses `terminal64.exe` dilarang di-kill secara paksa guna mencegah korupsi database transaksi dan tiket order MetaTrader.
