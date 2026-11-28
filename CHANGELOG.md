# Changelog — Blackout Contingency Orchestrator (BCO)

Semua perubahan penting pada proyek **Blackout Contingency Orchestrator (BCO)** dicatat di dokumen ini.

---

## [1.1.1] - 2026-11-29 — Auto-Wake Display on Countdown

### Ditambahkan & Diperbaiki
- **Auto-Wake Display Saat Countdown (`wake_display_on_countdown: true`)**: Menambahkan mekanisme Win32 tiga lapis di `src/gui_countdown.py` (`wake_display_for_alert()` & `release_display_wake()`):
  1. `SetThreadExecutionState(ES_CONTINUOUS | ES_DISPLAY_REQUIRED | ES_SYSTEM_REQUIRED)` untuk membangunkan & menjaga display menyala selama jendela konfirmasi 20 detik tampil.
  2. Zero-drift `SendInput` (`dx=+1/-1, dy=0`, `MOUSEEVENTF_MOVE`) untuk membangunkan panel/DPMS Windows 11 tanpa menggeser kursor.
  3. Non-blocking `SendMessageTimeoutW(HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER, -1, SMTO_ABORTIFHUNG, 250ms)` serta `self.root.lift()` agar popup langsung muncul di atas layar.
- **Pelepasan Aman di `finally:`**: `run_countdown_modal()` selalu memanggil `release_display_wake()` (`SetThreadExecutionState(ES_CONTINUOUS)`) pada thread yang sama ketika modal ditutup maupun saat fallback `TclError`.
- **Konfigurasi & Telemetri**: Menambahkan `"wake_display_on_countdown": true` di `config/orchestrator_config.json`, `bco_live_state.json`, dan payload audit `PHASE_1_GUI` (`COUNTDOWN_STARTED`).
- **Suite Simulasi Otomatis**: Diperluas dari `104 passed` menjadi **`108 passed`** (penambahan uji triple-layer Win32 display wake, resilience non-Windows/error, cleanup `finally:`, serta simulasi end-to-end daemon saat Display Off).

---

## [1.1.0] - 2026-11-28 — Sleep/Resume Awareness & Crash-Prevention

### Ditambahkan & Diperkeras
- **Deteksi Daya Windows `WM_POWERBROADCAST`**: `src/tray_indicator.py` menangani `PBT_APMSUSPEND`, `PBT_APMRESUMEAUTOMATIC`, dan `PBT_APMRESUMESUSPEND`, memetakan status `SLEEP_SUSPENDED` / `POST_RESUME_GRACE` pada icon & tooltip tray (`Mode Sleep (S3)` / `Bangun Sleep...`).
- **Pre-Sleep Office Auto-Save Non-Destruktif**: Menambahkan parameter `close_apps: bool = True` di `src/office_rescue.py`; saat PC masuk S3 (`pre_sleep_office_save: true`), daemon menyimpan dokumen aktif Word/Excel/PowerPoint secara terikat (`1.5s` budget, `close_apps=False`) tanpa menutup dokumen/aplikasi.
- **Post-Resume Grace Period & Early 3-Heartbeat Re-Arm**: Masa tenggang `30.0 detik` (`resume_grace_seconds`) pasca-bangun memblokir *false trigger* saat Wi-Fi melakukan *re-associate*, mereset IP/gateway di background, dan otomatis kembali `IDLE / ARMED` lebih awal setelah `3` heartbeat `HEALTHY`.
- **Loop Clock-Jump Fallback Guard & Sleep Guards**: `detect_sleep_clock_jump()` mendeteksi lonjakan waktu `>= 5.0 detik` (`sleep_clock_jump_threshold_seconds`) bila event Win32 terlewat, disertai penjagaan pada `should_skip_timeout_evaluation()`, `verify_before_trigger()`, dan penekanan `MAINS_FAIL` sesaat (`< 2s`) pasca-bangun.
- **Forensik KPI Sleep/Resume**: Menambahkan `SYSTEM_SLEEP_SUSPEND` / `SYSTEM_SLEEP_RESUME` beserta `total_sleep_suspends` & `total_sleep_resumes` pada `src/audit_logger.py` dan `scripts/bco_history_report.py`.
- **Suite Simulasi Otomatis**: Total pengujian diperluas dari `96 passed` menjadi **`104 passed`** (termasuk 8 uji Sleep/Resume baru, 0 error, 0 warning).

---

## [1.0.0] - 2026-11-28 — AM5 Sovereign Production Release

### Rilis Publik GitHub
- **Konfigurasi Aman + Override Lokal**: Mengubah `config/orchestrator_config.json` menjadi default publik yang aman (`dry_run: true`, `enable_os_shutdown: false`, `allowed_hostnames: []`, `require_install_marker: false`, `gateway_ip: "auto"`), menambahkan mekanisme overlay `apply_local_config_overlay()` untuk `config/orchestrator_config.local.json` (ter-ignore Git) + template `config/orchestrator_config.local.example.json`, serta indikator `config_local_override_active` pada `bco_live_state.json`.
- **Standar Repo Terbuka**: Menambahkan `LICENSE` (Apache-2.0), `requirements.txt`, dan `.gitattributes`; mengabaikan `config/installed_host.json` & `config/orchestrator_config.local.json` di `.gitignore`; membersihkan laporan ERC duplikat di root serta firmware v1.1 lama; serta memportabelkan path tool pada `hardware/generate_kicad_schematic.py`.
- **Dokumentasi Publik**: Menyusun ulang `README.md` dengan galeri hardware (topologi, skematik KiCad, perfboard, enclosure CAD), BOM ringkas 14 komponen, panduan keselamatan 5V vs 220V, serta Quick Start pengguna baru.

### Ditambahkan
- **Single Source of Truth Versioning**: Menambahkan `src/version.py`, `BCO_VERSION.json`, serta penyelarasan metadata pada `CITATION.cff`, `.zenodo.json`, `README.md`, dan `CHANGELOG.md`.
- **Anti-Kedip PLN Saat Countdown**: Menambahkan parameter `countdown_recovery_heartbeats_required` (default `3`), menaikkan `countdown_seconds` ke `20`, mereset streak saat terjadi kedip `MAINS_FAIL`, dan mengirim notifikasi tray saat pemulihan `AUTO_CANCELLED_RECOVERED`.
- **Chrome Direct End-Task (`browser_close_mode: "terminate"`)**: Menutup root window browser terlebih dahulu sebelum child renderer agar Chrome mempertahankan state crash-recovery (*Restore pages?*) secara instan.
- **Dual-Autostart Windows**: Menambahkan registrasi `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\BCO_Contingency_Daemon` di samping shortcut folder Startup pada `scripts/install_autostart_and_firewall.ps1` dan pembersihannya pada `scripts/stop_bco.ps1`.
- **Subsistem Log & Histori `v1.0.0`**:
  - Menambahkan tag `"bco_version": "1.0.0"` pada `bco_history.jsonl`, `bco_history.log`, `bco_contingency.log`, `BCO_Audit_*.json`, dan `bco_live_state.json`.
  - Menambahkan rotasi log otomatis berbasis ukuran (`rotate_log_if_needed`, batas default `5 MB`) menuju `Logs\archive\`.
  - Menambahkan redaksi privasi judul tab browser (`redact_browser_window_titles: true`) pada `capture_important_apps_snapshot()`.
  - Menambahkan `summarize_history()`, CLI `scripts/bco_history_report.py`, dan launcher satu klik `VIEW_BCO_HISTORY.bat`.
- **Peningkatan System Tray & Cockpit**: Menampilkan versi `v1.0.0`, status mode 3 tingkat (`DRY-RUN`, `LIVE Save & End-Task`, `LIVE Full Shutdown Aktif`), serta menu klik-kanan `"Buka Folder Log"`.

### Diperbaiki & Diperkeras
- **Hardening Real OS Shutdown (`Opsi C`)**: Flush eksplisit semua handler log sebelum `shutdown /s /f /t 3` dan penjagaan `_handle_manual_os_shutdown()` agar `SHUTDOWN_EXECUTING` milik BCO tidak tercatat keliru sebagai manual shutdown.
- **Filter Anti-Loopback `BCO_ACK`**: Mengabaikan paket UDP `BCO_ACK` di `_udp_listener_worker()` agar tidak terhitung sebagai heartbeat `HEALTHY`.
- **Stabilitas AM5 & Smart Auto-Rearm**: Host Lock `GOLDENRATIO1618`, toleransi UTF-8 BOM pada JSON (`utf-8-sig`), Office COM rescue dengan fallback lokal, serta auto-rearm & auto-reset cooldown setelah ESP32 stabil kembali.
- **Konsolidasi Launcher**: Mengubah `run_bco_silent.vbs` di root menjadi forwarder bersih menuju `scripts\run_bco_silent.vbs`.

### Verifikasi Hardware Nyata yang Lulus Menuju `v1.0.0`
- **Opsi A (`dry_run: true`)**: Simulasi lengkap tanpa shutdown nyata.
- **Opsi B (`dry_run: false, enable_os_shutdown: false`)**: Chrome Direct End-Task + *Restore pages?* + multi-unplug auto-rearm terverifikasi di audit `16:13:57` dan `16:15:32 WIB`.
- **Opsi C (`dry_run: false, enable_os_shutdown: true`)**: Real OS shutdown tuntas pada `16:22:25 WIB` (`BCO_Audit_20261128_162225.json`) + autorun pasca-reboot (`16:28:11 WIB`).
- **Uji Anti-Kedip PLN**: Cabut ESP32 → Countdown 20s → Colok lagi sebelum waktu habis → `3/3` paket `HEALTHY` memicu `AUTO_CANCELLED_RECOVERED` bersih (`16:35:37 WIB`, `BCO_Audit_20261128_163537.json`).
- **Suite Otomatis**: `pytest` lulus penuh (`96 passed`, 0 warning).
