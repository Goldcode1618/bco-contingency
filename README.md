# Blackout Contingency Orchestrator (BCO) `v1.1.1`

[![Version](https://img.shields.io/badge/version-1.1.1-blue.svg)](BCO_VERSION.json)
[![License](https://img.shields.io/badge/license-Apache--2.0-green.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11-0078D6.svg)](#quick-start-untuk-pengguna-baru)
[![Hardware](https://img.shields.io/badge/hardware-ESP32--C3-E7352C.svg)](#galeri-hardware)
[![Python](https://img.shields.io/badge/python-3.10%2B-3776AB.svg)](requirements.txt)

> **English Summary:** **Blackout Contingency Orchestrator (BCO)** is an open-hardware + Windows automation system that pairs a low-cost ESP32-C3 mains-collapse sentry (built from ordinary off-the-shelf electronic components) with a fail-safe background orchestrator daemon. When AC power drops, BCO verifies the outage via a Tri-Path decision matrix, resists short grid flickers (*anti-kedip*), saves active Microsoft Office documents via COM automation, cleanly terminates browsers to preserve *Restore pages?* session recovery, and executes an orderly Windows shutdown before your PC loses power.

---

## Masalah & Solusi

Di Indonesia, pemadaman listrik PLN sering terjadi mendadak—dan tak jarang langsung menyala lagi beberapa detik kemudian (*kedip*). Untuk PC desktop tanpa UPS penuh (atau dengan cadangan singkat), listrik padam berarti dokumen Word/Excel/PowerPoint belum tersimpan hilang, sesi browser ambyar, dan risiko korup sistem file meningkat.

**BCO** memecahkan masalah ini dengan dua lapis perlindungan terkoordinasi:
1. **Lapisan Hardware (ESP32-C3 Sentry Node)** — Menggunakan komponen standar yang mudah dibeli dan terjangkau (*1N5819*, *1N4148*, resistor pembagi tegangan, kapasitor decoupling, dan *ESP32-C3 SuperMini*), modul membaca hilangnya tegangan DC sisi +5V adaptor secara deterministik dan mengirim heartbeat **UDP 4Hz (port 50505)** beserta sinyal darurat **`MAINS_FAIL`**.
2. **Lapisan Software (Windows Daemon `bco_daemon.py`)** — Daemon *fail-safe* di Windows 10/11 dengan verifikasi **Tri-Path**, ketahanan **Anti-Kedip PLN**, **Office COM Rescue**, **Chrome Direct End-Task**, serta pencatatan audit forensik lengkap.

---

## Galeri Hardware

| Topologi Sistem | Skematik KiCad 10 |
| :---: | :---: |
| ![Topologi Sistem BCO](cad_and_wiring/schematics/BCO_SYSTEM_TOPOLOGY_v1.0.svg) | ![Skematik ESP32-C3 Sentry](hardware/bco_sentry_schematic.png) |
| **Tata Letak Perfboard** | **CAD Enclosure** |
| ![Layout Perfboard BCO](cad_and_wiring/board_layout/BCO_PERFBOARD_LAYOUT_v1.png) | ![CAD Enclosure BCO](cad_and_wiring/enclosure_cad/BCO_ENCLOSURE_CAD_v1.0.svg) |

- Dokumen vector PDF skematik: [`hardware/bco_sentry_schematic.pdf`](hardware/bco_sentry_schematic.pdf)
- Proyek sumber KiCad 10: [`hardware/bco_sentry_schematic.kicad_pro`](hardware/bco_sentry_schematic.kicad_pro)

---

## Cara Kerja: Arsitektur Tri-Path, 4-Phase & Anti-Kedip

```mermaid
flowchart LR
    ESP["ESP32-C3 Sentry\n(GPIO2 ADC Mains)"] -->|UDP :50505\nHEALTHY / MAINS_FAIL| DAEMON["bco_daemon.py\n(BCO v1.1.1)"]
    GW["Router Gateway\n(ICMP / TCP)"] -->|Tri-Path Probe| DAEMON
    DAEMON -->|Path A / B / C Terkonfirmasi| P1["Phase 1: Auto-Wake + Countdown 20s\n(Anti-Kedip: 3 HEALTHY Batal)"]
    P1 -->|EXPIRED / EXECUTE_NOW| P2["Phase 2: Office COM Rescue\n(+ Local Backup Fallback)"]
    P2 --> P3["Phase 3: Chrome Direct End-Task\n(Restore-Tabs) & App Mitigation"]
    P3 --> P4["Phase 4: Pre-Shutdown Verify\nFlush NTFS 2s + shutdown /s /f /t 3"]
    DAEMON --> LOGS["C:\\Contingency_Backup\\Logs\n(Audit JSON, History JSONL, Summary MD)"]
```

### Fitur Inti `BCO v1.1.1`
1. **Tri-Path Blackout Verification (`Path A / B / C`)**:
   - **Path A**: Paket instan `MAINS_FAIL` (`grid_state=0`) dari ESP32-C3 + verifikasi singkat saat router masih online.
   - **Path B**: Router & ESP32 sama-sama mati serta bebas beacon palsu (`SoftAP` mati → listrik total padam).
   - **Path C**: ESP32 offline (UDP & ICMP mati selama `7.0s`) sementara router tetap online.
2. **Anti-Kedip PLN (`countdown_recovery_heartbeats_required: 3`, `countdown_seconds: 20`)**:
   - Jika listrik menyala kembali saat popup countdown masih berjalan dan ESP32 mengirim **3 paket `HEALTHY` berturut-turut**, BCO membatalkan kontingensi (`AUTO_CANCELLED_RECOVERED`), tidak menutup Office/Chrome, mereset cooldown, memunculkan notifikasi tray, dan langsung kembali ke status `IDLE / ARMED`.
3. **Office COM Rescue + Local Backup Fallback**:
   - Menyimpan dokumen aktif Microsoft Word, Excel, dan PowerPoint via COM Automation, dengan fallback cadangan otomatis ke `C:\Contingency_Backup\` untuk dokumen baru yang belum pernah di-save.
4. **Chrome Direct End-Task (`browser_close_mode: "terminate"`)**:
   - Menutup root window browser terlebih dahulu sebelum child renderer agar Chrome menyimpan state sesi dan langsung menawarkan tombol **"Restore pages?"** saat dibuka ulang.
5. **Pre-Shutdown Verification Gate, Flush & Hardened Real Shutdown**:
   - Memastikan target end-task bersih (`remaining_endtask_count == 0`), menunggu flush NTFS `2.0s`, melakukan flush seluruh file log ke disk, menjaga sinyal `WM_QUERYENDSESSION` agar tidak tercatat keliru sebagai manual shutdown, lalu mengeksekusi `shutdown /s /f /t 3`.
6. **Sleep/Resume Awareness & Pre-Sleep Office Save (`v1.1.0`)**:
   - Menangani event daya Windows `WM_POWERBROADCAST` (`PBT_APMSUSPEND` / `PBT_APMRESUMEAUTOMATIC` / `PBT_APMRESUMESUSPEND`) serta fallback *Loop Clock-Jump Guard* (`>= 5.0s`).
   - Menyimpan dokumen Office aktif secara non-destruktif sebelum masuk Sleep (`pre_sleep_office_save: true`, batas `1.5s`, `close_apps=False`), mengaktifkan *Post-Resume Grace* (`30s`) agar Wi-Fi reconnect bersih tanpa false shutdown, dan otomatis siap lebih awal setelah `3` heartbeat `HEALTHY`.
7. **Auto-Wake Display Saat Countdown (`v1.1.1`)**:
   - Saat monitor sedang mati (*Display Off* / `VIDEOIDLE`) dan pemadaman terverifikasi, BCO otomatis membangunkan layar melalui tiga lapis Win32 non-blocking (`SetThreadExecutionState`, zero-drift `SendInput`, `SendMessageTimeoutW` `SC_MONITORPOWER=-1` + `root.lift()`) sehingga kartu konfirmasi 20 detik langsung terlihat, lalu melepaskan `ES_DISPLAY_REQUIRED` secara bersih di blok `finally:`.
8. **Forensik Log & Privasi `v1.1.1`**:
   - Setiap catatan riwayat menyertakan `"bco_version": "1.1.1"`, rotasi arsip otomatis (`history_log_max_bytes: 5 MB`), dan redaksi privasi judul tab browser (`redact_browser_window_titles: true`).

---

## Bill of Materials (BOM) Ringkas

Seluruh komponen mudah ditemukan di toko elektronika umum dengan biaya rendah:

| RefDes | Komponen | Qty |
| :--- | :--- | :---: |
| **U1** | ESP32-C3 SuperMini (RISC-V Wi-Fi, Pitch 2.54mm) | 1 |
| **J1** | Terminal Blok Baut 2-Pin KF301-2P (5.08mm) | 1 |
| **D1** | Dioda Schottky 1N5819 (40V 1A) | 1 |
| **D2** | Dioda Fast Switching 1N4148 (100V 150mA) | 1 |
| **C1** | Kapasitor Elektrolit 100µF 16V / 25V | 1 |
| **C2** | Kapasitor Keramik MLCC 100nF (Kode 104) | 1 |
| **C3** | Kapasitor Keramik MLCC 100nF (Kode 104) | 1 |
| **R1** | Resistor Metal Film 10 kΩ (1%, 1/4W) | 1 |
| **R2** | Resistor Metal Film 18 kΩ (1%, 1/4W) | 1 |
| **R_LED** | Resistor 1 kΩ (1/4W) | 1 |
| **LED1** | LED Indikator Hijau 3mm | 1 |
| **HDR1-2** | Female Header 1x8 Pitch 2.54mm | 2 |
| **PCB** | Perfboard FR4 Double-Sided (potong 50 × 30 mm) | 1 |
| **BOX** | Enclosure Plastik ABS X5 (60 × 36 × 25 mm) | 1 |

📖 Panduan perakitan & verifikasi multimeter langkah demi langkah: [`hardware/PANDUAN_WIRING_DAN_PERAKITAN.md`](hardware/PANDUAN_WIRING_DAN_PERAKITAN.md) dan [`cad_and_wiring/BCO_CAD_AND_WIRING_MASTER.md`](cad_and_wiring/BCO_CAD_AND_WIRING_MASTER.md).

> [!CAUTION]
> **Keselamatan Listrik:** Rangkaian sensor **HANYA** membaca sisi sekunder **+5V DC** dari adaptor USB/DC terisolasi. **JANGAN PERNAH** menghubungkan pin sensor atau modul ESP32-C3 secara langsung ke tegangan listrik AC 220V!

---

## Quick Start untuk Pengguna Baru

1. **Rakit Hardware Sentry Node**  
   Ikuti urutan solder dan uji multimeter pada [`hardware/PANDUAN_WIRING_DAN_PERAKITAN.md`](hardware/PANDUAN_WIRING_DAN_PERAKITAN.md).
2. **Flash Firmware ESP32-C3**  
   Salin [`firmware/bco_sentry_esp32c3/wifi_secrets.example.h`](firmware/bco_sentry_esp32c3/wifi_secrets.example.h) menjadi `wifi_secrets.h` *(ter-ignore Git, jangan pernah di-commit)*, isi SSID/password Wi-Fi Anda, lalu flash [`firmware/bco_sentry_esp32c3/bco_sentry_esp32c3.ino`](firmware/bco_sentry_esp32c3/bco_sentry_esp32c3.ino) melalui Arduino IDE dengan board **`ESP32C3 Dev Module`** (komunikasi **UDP port 50505**).
3. **Instal Dependensi Python di PC Windows (Python 3.10+)**  
   ```powershell
   pip install -r requirements.txt
   ```
4. **Uji Aman Mode Bawaan (`DRY-RUN`)**  
   Konfigurasi publik [`config/orchestrator_config.json`](config/orchestrator_config.json) secara bawaan aktif dalam mode aman (`"dry_run": true`, `"enable_os_shutdown": false`). Klik ganda [`RUN_BCO.bat`](RUN_BCO.bat) dari File Explorer, pastikan ikon tray BCO menunjukkan `HEALTHY`, lalu uji mencabut adaptor ESP32-C3 untuk memverifikasi popup countdown dan log simulasi tanpa menutup aplikasi atau mematikan PC.
5. **Aktifkan Mode `LIVE` dengan Config Lokal**  
   Salin [`config/orchestrator_config.local.example.json`](config/orchestrator_config.local.example.json) menjadi `config/orchestrator_config.local.json` *(ter-ignore Git)*. Jalankan perintah `hostname` di terminal dan masukkan nama PC Anda ke `allowed_hostnames`, lalu pasang Dual-Autostart & host marker:
   ```powershell
   powershell -ExecutionPolicy Bypass -Command "& '.\scripts\install_autostart_and_firewall.ps1' -InstallStartup"
   ```
6. **Aktifkan OS Shutdown Bertahap**  
   Uji terlebih dahulu dengan `"dry_run": false, "enable_os_shutdown": false` (*LIVE Save & End-Task*). Hanya aktifkan `"enable_os_shutdown": true` di `config/orchestrator_config.local.json` setelah uji simpan Office & pemulihan tab browser terbukti berjalan bersih di mesin Anda.

---

## Mode Keamanan

| Mode | `dry_run` | `enable_os_shutdown` | Perilaku Saat Outage Terkonfirmasi |
| :--- | :---: | :---: | :--- |
| **DRY-RUN (Bawaan Repo)** | `true` | `false` | Countdown tampil & log forensik tercatat, **tidak** menutup aplikasi dan **tidak** shutdown OS |
| **LIVE Save & End-Task** | `false` | `false` | Menjalankan Office COM Rescue & menutup app/browser target (*Restore pages?*), **belum** shutdown OS |
| **LIVE Full Shutdown Aktif** | `false` | `true` | Menjalankan seluruh mitigasi + verifikasi + `shutdown /s /f /t 3` |

---

## Konfigurasi

BCO menggunakan konfigurasi berlapis agar repository publik tetap aman dan setelan mesin Anda tetap privat:
- **Basis Publik (Tracked)**: [`config/orchestrator_config.json`](config/orchestrator_config.json) — default aman (`dry_run: true`, `enable_os_shutdown: false`, `gateway_ip: "auto"`, `allowed_hostnames: []`).
- **Override Lokal (Gitignored)**: `config/orchestrator_config.local.json` (template: [`config/orchestrator_config.local.example.json`](config/orchestrator_config.local.example.json)) — menimpa kunci yang dipilih secara lokal saat startup.

| Parameter | Bawaan Publik | Fungsi |
| :--- | :---: | :--- |
| `countdown_seconds` | `20` | Durasi jendela peringatan sebelum mitigasi Phase 2–4 |
| `countdown_recovery_heartbeats_required` | `3` | Jumlah paket `HEALTHY` berturut-turut untuk membatalkan countdown (*anti-kedip*) |
| `browser_close_mode` | `"terminate"` | Mode penutupan browser agar mendukung pemulihan tab (*Restore pages?*) |
| `redact_browser_window_titles` | `true` | Menyensor judul tab browser pada log/snapshot audit |
| `history_log_max_bytes` | `5242880` | Batas ukuran rotasi arsip log (`5 MB`) ke `Logs/archive/` |
| `resume_grace_seconds` | `30.0` | Masa tenggang stabilisasi Wi-Fi setelah bangun dari S3 Sleep (batal lebih awal pada `3` paket `HEALTHY`) |
| `sleep_clock_jump_threshold_seconds` | `5.0` | Ambang deteksi *clock jump* sebagai cadangan bila event `WM_POWERBROADCAST` terlewat |
| `pre_sleep_office_save` | `true` | Simpan dokumen Office non-destruktif (`close_apps=false`) sesaat sebelum PC masuk S3 Sleep |
| `backup_dir` | `"C:\\Contingency_Backup"` | Direktori penyimpanan dokumen fallback & folder `Logs/` |
| `gateway_ip` | `"auto"` | Deteksi otomatis gateway fisik aktif (bisa di-pin di override lokal) |

---

## Operasi Harian, Peta Log & Struktur Direktori

| Aksi | Cara Menjalankan |
| :--- | :--- |
| **Jalankan BCO Background + System Tray** | Klik ganda [`RUN_BCO.bat`](RUN_BCO.bat) dari File Explorer |
| **Hentikan BCO Bersih (Stop Flag)** | Klik ganda [`STOP_BCO.bat`](STOP_BCO.bat) atau klik kanan tray → *Matikan BCO* |
| **Lihat Ringkasan Riwayat & Ekspor Laporan** | Klik ganda [`VIEW_BCO_HISTORY.bat`](VIEW_BCO_HISTORY.bat) |
| **Buka Cockpit Telemetry 4-Kuadran (TUI)** | Jalankan [`launch_bco_cockpit.bat`](launch_bco_cockpit.bat) |
| **Pasang / Hapus Dual-Autostart & Host Marker** | `powershell -ExecutionPolicy Bypass -Command "& '.\scripts\install_autostart_and_firewall.ps1' -InstallStartup"` |
| **Jalankan Uji Otomatis (`pytest`)** | `python -m pytest -v` |

### Peta Folder Log & Histori (`C:\Contingency_Backup\Logs\`)

| File / Folder | Fungsi |
| :--- | :--- |
| `bco_history.jsonl` | Ledger histori machine-readable terstruktur (boot autorun, trigger BCO, auto-rearm, manual shutdown, versi BCO) |
| `bco_history.log` | Ledger histori human-readable dengan format `[WIB] [v1.1.1] [HOST] [EVENT]` |
| `BCO_History_Summary.md` | Laporan ringkasan statistik & kronologi terbaru hasil generator [`scripts/bco_history_report.py`](scripts/bco_history_report.py) |
| `bco_daemon.log` | Log diagnostik rotating worker daemon, UDP listener, verifikasi Tri-Path, dan Phase 1–4 |
| `bco_contingency.log` | Garis waktu audit kronologis per sesi trigger BCO |
| `BCO_Audit_*.json` | Laporan audit forensik lengkap per kejadian trigger BCO (`PHASE_1_GUI` s.d. `PHASE_4_SHUTDOWN`) |
| `bco_last_session_recovery.json` | Snapshot pra/pasca mitigasi sesi terakhir untuk `POST_BOOT_RECOVERY_REPORT` |
| `bco_live_state.json` | Status IPC realtime (dipakai System Tray & Telemetry Cockpit) |
| `archive\` | Arsip log hasil rotasi ukuran otomatis & arsip `pre_v1/` pengujian pra-rilis |

### Struktur Direktori Utama

- `config/` — Basis konfigurasi publik (`orchestrator_config.json`), template lokal (`orchestrator_config.local.example.json`), dan whitelist proses (`whitelist.json`). *(File `installed_host.json` & `orchestrator_config.local.json` bersifat lokal dan ter-ignore Git).*
- `src/` — Kode inti Python (`version.py`, `bco_daemon.py`, `audit_logger.py`, `process_manager.py`, `office_rescue.py`, `gui_countdown.py`, `tray_indicator.py`, `system_monitor.py`, `tui_cockpit.py`).
- `scripts/` — Utilitas launcher (`run_bco_silent.vbs`), installer autostart/firewall (`install_autostart_and_firewall.ps1`), kill-switch (`stop_bco.ps1`), dan viewer riwayat (`bco_history_report.py`).
- `firmware/` — Firmware ESP32-C3 Sentry node ([`bco_sentry_esp32c3.ino`](firmware/bco_sentry_esp32c3/bco_sentry_esp32c3.ino) & template [`wifi_secrets.example.h`](firmware/bco_sentry_esp32c3/wifi_secrets.example.h)).
- `hardware/` & `cad_and_wiring/` — Skema KiCad 10, layout perfboard, CAD enclosure DXF/SVG, dan panduan perakitan.
- `tests/` — Suite unit test & simulasi blackout (`pytest`).
- Root metadata — [`BCO_VERSION.json`](BCO_VERSION.json), [`CHANGELOG.md`](CHANGELOG.md), [`LICENSE`](LICENSE), [`requirements.txt`](requirements.txt), [`CITATION.cff`](CITATION.cff), [`.zenodo.json`](.zenodo.json).

---

## Referensi Deployment (AM5 / `GOLDENRATIO1618`)

`BCO v1.1.1` telah diuji langsung pada workstation AM5 (**Windows 11, Ryzen 5 8600G / 32GB DDR5**) berpasangan dengan **ESP32-C3 Sentry**:
- **Opsi A (`dry_run: true`)** & **Opsi B (`LIVE Save & End-Task`)**: Office COM rescue + Chrome Direct End-Task dengan *Restore pages?* + auto-rearm terverifikasi bersih.
- **Opsi C (`LIVE Full Shutdown Aktif`)**: Real OS shutdown (`shutdown /s /f /t 3`), audit forensik utuh hingga disk, dan Dual-Autostart pasca cold-boot terverifikasi.
- **Uji Anti-Kedip PLN**: Cabut ESP32 → Countdown 20s → Colok ulang sebelum waktu habis → `3/3` heartbeat `HEALTHY` membatalkan shutdown dalam hitungan milidetik dan kembali `IDLE / ARMED`.
- **Proteksi Sleep/Resume**: Simulasi `WM_POWERBROADCAST` (`PBT_APMSUSPEND` / `PBT_APMRESUME*`), pre-sleep save non-destruktif, early 3-heartbeat re-arm, dan clock-jump fallback guard terverifikasi.
- **Auto-Wake Display (`v1.1.1`)**: Triple-layer Win32 wake (`SetThreadExecutionState`, zero-drift `SendInput`, non-blocking `SendMessageTimeoutW`) + pelepasan `ES_CONTINUOUS` pada blok `finally:` terverifikasi via Win32 smoke test & simulasi daemon.
- **Suite Otomatis**: `108 passed` (`pytest -v -W error::pytest.PytestUnhandledThreadExceptionWarning`, 0 error, 0 warning).

---

## Lisensi & Sitasi

- **Lisensi:** Dirilis di bawah [Apache License 2.0](LICENSE).
- **Penulis:** Ahmad Rifa'i Wibisono (ORCID: [0009-0001-0120-5791](https://orcid.org/0009-0001-0120-5791)) — Universitas Muhammadiyah Prof. DR. HAMKA (UHAMKA).
- **Sitasi Akademik:** Lihat [`CITATION.cff`](CITATION.cff) atau gunakan tombol *Cite this repository* di GitHub.
