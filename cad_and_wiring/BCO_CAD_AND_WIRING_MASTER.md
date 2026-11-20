# BCO Sentry Node — Master Netlist, Wiring, & Mechanical Assembly Guide v1.1

> **Sistem**: Blackout Contingency Orchestrator (BCO) — Hardware Sensor Layer  
> **Modul**: BCO Mains Sense & UDP Sentry Node (ESP32-C3 SuperMini)  
> **Paket Dokumen**: BCO-PKG-ENG-001  
> **Lokasi Workspace**: `C:\Antigravity\BCO-CONTINGENCY\cad_and_wiring\`  
> **Status**: APPROVED / PRODUCTION READY (v1.1)  
> **Tanggal Rilis**: 2026-10-31  

---

## 1. Ringkasan Eksekutif & Penyelarasan Parameter Rekayasa

BCO Sentry Node adalah modul perangkat keras sensor pemantau tegangan jala listrik PLN mandiri yang berfungsi memancarkan paket denyut jantung (*heartbeat datagram*) UDP 4Hz (`port 50505`) ke workstation AM5 (`GOLDENRATIO1618`). Begitu terjadi pemadaman listrik, modul kehilangan daya seketika atau mendeteksi penurunan tegangan sebelum mati, memicu orkestrasi kontingensi di PC workstation.

### 1.1 Validasi Pembagi Tegangan ADC (Bebas Saturasi)
- **Titik Sadapan Sinyal**: Sadapan diambil langsung dari rel masukan mentah **`+5V_RAW`** sebelum dioda Schottky $D_1$ 1N5819. Hal ini menjamin bahwa begitu listrik AC PLN padam, tegangan pembagi langsung jatuh ke $0\text{ V}$ dalam orde mikrodetik tanpa ditahan oleh kapasitor penyaring $C_1$.
- **Nilai Resistor**: $R_1 = 10\text{ k}\Omega$ (1% Metal Film) dan $R_2 = 18\text{ k}\Omega$ (1% Metal Film).
- **Rasio Pembagi Tegangan**:
  $$\alpha = \frac{R_2}{R_1 + R_2} = \frac{18\text{ k}\Omega}{10\text{ k}\Omega + 18\text{ k}\Omega} = \frac{18}{28} \approx \mathbf{0.6429}$$
- **Tegangan Nominal ADC pada $5.00\text{ V}$**:
  $$V_{sense} = 5.00\text{ V} \times \frac{18}{28} \approx \mathbf{3.214\text{ VDC}}$$
- **Margin Dinamis**: Batas atas tegangan masukan ADC ESP32-C3 pada atenuasi 11dB (rentang skala penuh $3.30\text{ V}$) memberikan pembacaan aman dengan margin keselamatan $86\text{ mV}$ di bawah rel $3.30\text{ V}$. Memberikan pembacaan ADC mentah sekitar $\approx 3988$ counts (pada resolusi 12-bit, $0-4095$). Ambang batas deteksi pemadaman (*brownout threshold*) disetel pada firmware pada $\le 3000$ counts ($\le 2.41\text{ V}$), memberikan margin kekebalan derau sebesar $> 0.80\text{ V}$.
- **Penyaring Derau Frekuensi Rendah (LPF)**:
  - Resistansi Thevenin: $R_{th} = R_1 \parallel R_2 = \frac{10000 \times 18000}{28000} \approx 6.429\text{ k}\Omega$.
  - Kapasitor Filter: $C_3 = 100\text{ nF}$ MLCC keramik.
  - Frekuensi Cutoff:
    $$f_c = \frac{1}{2\pi \times R_{th} \times C_3} = \frac{1}{2\pi \times 6428.57 \times 100 \times 10^{-9}} \approx \mathbf{247.6\text{ Hz}}$$
    *Karakteristik*: Menepis dengung AC 50Hz/100Hz serta derau switching RF Wi-Fi dengan konstanta waktu respons transien $\tau = R_{th} C_3 \approx 0.643\text{ ms}$.
- **Proteksi Tegangan Lebih (Clamping Diode)**: Dioda $D_2$ 1N4148 menghubungkan anoda ke pin `GPIO 2` (X13, Y3) dan katoda langsung ke pin `3V3` ESP32-C3 (X13, Y4). Jika terjadi lonjakan tegangan transient $> 3.9\text{ V}$ ($3.3\text{ V} + 0.6\text{ V}$), dioda akan menjepit kelebihan tegangan ke rel 3.3V guna melindungi gerbang CMOS ADC ESP32-C3.

### 1.2 Karakteristik Hold-Up Daya & Mode Deteksi (Dead Man's Switch)
- **Kapasitor Rel Internal**: $C_1 = 100\mu\text{F}\text{ 16V}$ (Elco Radial) dan $C_2 = 100\text{ nF}$ (MLCC).
- **Tegangan Rel Terproteksi**: $V_{rail} = V_{in} - V_{D1} = 5.00\text{ V} - 0.35\text{ V} \approx 4.65\text{ VDC}$.
- **Batas Minimum Dropout LDO ESP32-C3**: $V_{min} = 3.30\text{ V} + 0.20\text{ V} = 3.50\text{ VDC}$.
- **Delta Tegangan yang Dapat Digunakan**: $\Delta V = 4.65\text{ V} - 3.50\text{ V} = 1.15\text{ VDC}$.
- **Arus Beban Aktif Wi-Fi ESP32-C3**: $I_{active} \approx 180 - 250\text{ mA}$ (nominal $200\text{ mA}$).
- **Kalkulasi Waktu Tahan Energi Cadangan ($t_{holdup}$)**:
  $$t_{holdup} = \frac{C_1 \times \Delta V}{I_{active}} = \frac{100 \times 10^{-6}\text{ F} \times 1.15\text{ V}}{0.20\text{ A}} = \mathbf{0.575\text{ ms}} \quad (< 1\text{ ms})$$
- **Konfirmasi Mode Desain**:
  Karena satu siklus transmisi Wi-Fi UDP membutuhkan waktu $\ge 15 - 25\text{ ms}$, kapasitor $100\mu\text{F}$ secara fisik **tidak dapat** mengirimkan paket *Dying Gasp* (`status: "MAINS_FAIL"`) setelah listrik terputus. Oleh karena itu, modul dirancang secara murni dan deterministik sebagai **Dead Man's Switch**:
  1. Modul memancarkan heartbeat UDP secara terus-menerus pada laju 4Hz (setiap 250 ms) selama daya hadir.
  2. Saat listrik padam, modul mati seketika ($< 2\text{ ms}$).
  3. Workstation `bco_daemon.py` mendeteksi hilangnya 3 denyut berturut-turut ($> 750\text{ ms}$) dikombinasikan dengan kegagalan ICMP ping router gateway `192.168.1.1` untuk mendeklarasikan pemadaman listrik secara pasti tanpa *false positive*.

---

## 2. Bill of Materials (BOM) Terverifikasi

| No | RefDes | Nilai / Kode | Deskripsi & Toleransi | Footprint / Package | Qty | Fungsi pada Sirkuit |
|:---:|:---|:---|:---|:---|:---:|:---|
| 1 | **U1** | ESP32-C3 SuperMini | RISC-V 160MHz, Wi-Fi 2.4GHz, 4MB Flash | Modul DIP-16 (Pitch 2.54mm) | 1 | Unit pemroses & pemancar UDP 4Hz |
| 2 | **J1** | KF301-2P (5.08mm) | Terminal Blok Baut 2-Pin Biru | THT Pitch 5.08mm | 1 | Terminal masukan kabel daya 5V adaptor |
| 3 | **D1** | 1N5819 | Dioda Schottky 40V 1A ($V_F \approx 0.35\text{V}$) | DO-41 Axial | 1 | Proteksi polaritas terbalik input daya |
| 4 | **D2** | 1N4148 | Dioda Fast Switching 100V 150mA | DO-35 Glass Axial | 1 | Clamping tegangan GPIO 2 ke rel 3.3V |
| 5 | **C1** | 100µF 16V (atau 25V) | Kapasitor Elektrolit Aluminium Radial | Radial Ø6.3mm Pitch 2.5mm | 1 | Bulk decoupling & penyerap ripple daya |
| 6 | **C2** | 100nF (0.1µF) 50V | Kapasitor Keramik MLCC (Kode: 104) | Radial Pitch 2.54mm | 1 | Bypass frekuensi tinggi rel daya +5V |
| 7 | **C3** | 100nF (0.1µF) 50V | Kapasitor Keramik MLCC (Kode: 104) | Radial Pitch 2.54mm | 1 | Filter derau frekuensi tinggi pada ADC |
| 8 | **R1** | 10 kΩ (1%) | Resistor Metal Film 1/4W (Cokelat-Hitam-Hitam-Merah-Cokelat) | Axial DIN 0207 | 1 | Lengan atas pembagi tegangan sense |
| 9 | **R2** | 18 kΩ (1%) | Resistor Metal Film 1/4W (Cokelat-Abu-Abu-Hitam-Merah-Cokelat) | Axial DIN 0207 | 1 | Lengan bawah pembagi tegangan sense |
| 10 | **R_LED** | 1 kΩ (5% / 1%) | Resistor Metal/Carbon 1/4W (Cokelat-Hitam-Merah-Emas) | Axial DIN 0207 | 1 | Pembatas arus LED daya |
| 11 | **LED1** | Hijau 3mm | LED Indikator Intensitas Tinggi ($V_F \approx 2.1\text{V}$) | Radial LED 3mm T-1 | 1 | Indikator visual kehadiran daya AC |
| 12 | **HDR1-2**| Female Header 1x8 | Header Lubang Jarum Lurus Pitch 2.54mm | 1x8 Single Row Female | 2 | Dudukan socket modul ESP32-C3 |
| 13 | **PCB** | Double-Sided FR4 | Perfboard matriks tembaga berlapis timah | $19 \times 11$ lubang ($48.3 \times 27.9\text{ mm}$) | 1 | Papan sirkuit perakitan mekatronika |
| 14 | **BOX** | Enclosure ABS X5 | Kotak proyek plastik dengan sekrup penutup | $60.0 \times 36.0 \times 25.0\text{ mm}$ | 1 | Kotak pelindung sirkuit akhir |

---

## 3. Matriks Interkoneksi Netlist Pin-by-Pin (Point-to-Point)

| Nama Net (Jaringan) | Titik Asal (Komponen / Pin) | Titik Interkoneksi Tujuan | Koordinat Perfboard | Catatan Sinyal & Nilai |
|:---|:---|:---|:---:|:---|
| **NET_VIN_RAW** | J1 Pin 1 | D1 Anoda, Jumper R1(+) | X2, Y5 $\to$ X3, Y5 $\to$ X3, Y4 | Tegangan masukan mentah adaptor 5.0V |
| **NET_GND_MAIN** | J1 Pin 2 | C1(-), C2(-), LED1(-), R2(-), C3(-), U1 Pin 2 | X2, Y7 $\to$ X12, Y7 $\to$ X12, Y4 + Jalur Luar X1 $\to$ X10, Y1 $\to$ X11, Y2 | Rel Ground Bintang Bersama (0V) |
| **NET_5V_SYS** | D1 Katoda | C1(+), C2(+), R_LED(+), U1 Pin 1 (5V) | X5, Y5 $\to$ X8, Y5 $\to$ X11, Y5 $\to$ X11, Y4 | Rel daya internal terproteksi $\approx 4.65\text{ VDC}$ |
| **NET_ADC_SENSE** | R1 Pin 2 (Kaki Bawah) | R2(+), C3(+), D2 Anoda, U1 Pin 6 (GPIO 2) | X9, Y4 $\to$ X9, Y3 $\to$ X10, Y3 $\to$ X11, Y3 $\to$ X13, Y3 $\to$ X16, Y4 | Sinyal pembagi tegangan sense nominal $3.214\text{ VDC}$ |
| **NET_3V3_CLAMP** | D2 Katoda | U1 Pin 3 (3V3 LDO Out) | X13, Y4 (Kaki Pad Socket U1:3) | Rel penjepit proteksi tegangan lebih |
| **NET_LED_ANODE** | R_LED Pin 2 | LED1 Anoda (+) | X8, Y5 $\to$ X8, Y6 | Sambungan seri pembatas arus LED |

---

## 4. Analisis Ruang Bebas Vertikal (Z-Axis Stackup Clearance)

Ruang bersih vertikal internal kotak ABS X5 adalah **$20.0\text{ mm}$** dari dasar ke atap penutup:

| Elemen Susunan | Ketinggian Elemen | Akumulasi Z-Axis | Jarak Bebas ke Tutup ($20.0\text{ mm}$) | Status |
|:---|:---:|:---:|:---:|:---:|
| **Lantai Kotak ABS X5** | $0.00\text{ mm}$ | $0.00\text{ mm}$ | $20.00\text{ mm}$ | Acuan Dasar |
| **Papan Perfboard FR4** | $1.60\text{ mm}$ | $1.60\text{ mm}$ | $18.40\text{ mm}$ | PASS |
| **Socket Female Header 1x8** | $8.50\text{ mm}$ | $10.10\text{ mm}$ | $9.90\text{ mm}$ | PASS |
| **Modul ESP32-C3 SuperMini** | $3.60\text{ mm}$ | **$13.70\text{ mm}$** | **$+6.30\text{ mm}$** | **CLEARANCE BESAR (PASS)** |
| **Kapasitor Elco C1 (100µF 16V)** | $11.00\text{ mm}$ | **$12.60\text{ mm}$** | **$+7.40\text{ mm}$** | **PASS** |
| **Terminal Blok KF301-2P** | $10.00\text{ mm}$ | **$11.60\text{ mm}$** | **$+8.40\text{ mm}$** | **PASS** |
| **LED 3mm (LED1)** | $5.30\text{ mm}$ | **$6.90\text{ mm}$** | Sejajar lubang intip | **PASS** |

---

## 5. Panduan Pengeboran Casing (Dual-Access Blueprint)

1. **Bukaan Dinding Kiri (Kabel Terminal KF301-2P)**:
   - Lubang bor bulat diameter $\varnothing 5.5\text{ mm}$.
   - Titik pusat: $X = 6.0\text{ mm}$ dari tepi belakang luar, $Z = 8.0\text{ mm}$ dari dasar casing.
2. **Bukaan Dinding Kanan (Port USB-C ESP32-C3 SuperMini)**:
   - Slot persegi panjang $10.0\text{ mm (Lebar)} \times 4.0\text{ mm (Tinggi)}$ dengan radius sudut $R = 1.0\text{ mm}$.
   - Titik pusat: Sejajar lurus dengan konektor USB-C modul ($Z = 11.5\text{ mm}$ dari dasar casing).
3. **Bukaan Tutup Atas (Lubang Intip LED1)**:
   - Lubang bor tembus diameter $\varnothing 3.2\text{ mm}$ tepat di atas kubah LED1 hijau.

---

## 6. Urutan Penyolderan & Perakitan Langkah-demi-Langkah

Lakukan penyolderan komponen dari profil terendah menuju profil tertinggi untuk menjaga kestabilan posisi saat papan dibalik:

1. **Langkah 1 — Pemotongan Papan FR4**:
   - Gergaji papan FR4 ukuran $19\text{ lubang} \times 11\text{ lubang}$ ($48.0 \times 28.0\text{ mm}$).
   - Kikir sudut-sudutnya membentuk chamfer $2.0 \times 2.0\text{ mm}$ ($45^\circ$).
   - Bersihkan debu tembaga menggunakan alkohol isopropil (IPA).
2. **Langkah 2 — Dioda Sinyal & Resistor (Profil Rendah)**:
   - Pasang dioda $D_2$ 1N4148 pada kolom X13 (anoda di Y3, gelang katoda hitam di Y4 terhubung langsung ke pin 3V3).
   - Pasang resistor $R_1$ ($10\text{ k}\Omega$ 1%), $R_2$ ($18\text{ k}\Omega$ 1%), dan $R_{\text{LED}}$ ($1\text{ k}\Omega$).
3. **Langkah 3 — Kapasitor Keramik & Dioda Daya**:
   - Pasang $C_2$ ($100\text{ nF}$) dan $C_3$ ($100\text{ nF}$ MLCC).
   - Pasang dioda Schottky $D_1$ 1N5819 (gelang perak katoda menghadap ke rel +5V internal).
4. **Langkah 4 — Socket Female Header ESP32-C3**:
   - Pasang dua strip female header $1\times 8$ pada Baris Y4 dan Baris Y10.
   - Solder kaki sudut terlebih dahulu untuk memastikan posisinya tegak lurus $90^\circ$ sebelum menyolder seluruh kaki.
5. **Langkah 5 — Komponen Tinggi (Elco, LED, Terminal Blok)**:
   - Pasang LED1 hijau 3mm (kaki panjang / anoda di X8, Y6).
   - Pasang kapasitor elektrolit $C_1$ ($100\mu\text{F}$ 16V, strip putih negatif di X6, Y7).
   - Pasang terminal blok baut `KF301-2P` dengan lubang kabel menghadap ke luar kiri (X1).
6. **Langkah 6 — Pembuatan Jalur Solder Bawah (Bottom Solder Bridges)**:
   - Buat jembatan timah tebal pada rel daya merah, ground biru (termasuk bus luar X1), dan sense hijau sesuai Lembar 2.
   - **ATURAN MUTLAK**: Kosongkan area lubang matriks di bawah antena RF ESP32-C3 (X17-X19, Y5-Y9) dari segala bentuk timah atau kawat!

---

## 7. Protokol Uji Keselamatan Dingin & Titik Uji (Test Points)

> [!CAUTION]
> **DILARANG KERAS MEMASANG IC ESP32-C3 KE SOCKET SEBELUM 4 UJI DINGIN BERIKUT LULUS 100%!**

### 7.1 Uji Hubung Singkat (Short Circuit Test)
Setel multimeter ke mode resistansi ($\Omega$):
- **`TP_5V_IN` (J1 Pin 1) ke `TP_GND` (J1 Pin 2)**: Nilai mula-mula rendah lalu naik hingga $> 500\text{ k}\Omega$ seiring pengisian $C_1$. *Gagal jika beeper bunyi atau resistansi $< 100\text{ }\Omega$*.
- **`TP_5V_AFTER_D1` (Katoda D1) ke `TP_GND`**: Harus terbaca $> 25\text{ k}\Omega$.
- **`TP_GPIO2` (Socket Pin 6) ke `TP_GND`**: Harus terbaca persis **$18.0\text{ k}\Omega \pm 1\%$** ($R_2$).
- **Socket Pin 3 (3V3) ke `TP_GND`**: Harus terbaca $\text{OL}$ atau $> 1\text{ M}\Omega$.

### 7.2 Uji Daya Terbatas Tanpa MCU (Dry Power-On Test)
1. Hubungkan adaptor 5.0V ke terminal J1 tanpa memasang modul ESP32-C3.
2. LED1 hijau harus menyala terang dan stabil.
3. Ukur tegangan DC:
   - `TP_5V_IN`: Terbaca $4.90 - 5.10\text{ VDC}$.
   - `TP_5V_AFTER_D1`: Terbaca $4.60 - 4.75\text{ VDC}$ ($V_F \approx 0.35\text{ V}$).
   - `TP_GPIO2`: Terbaca **$3.15 - 3.25\text{ VDC}$** ($V_{\text{sense}}$ nominal $3.214\text{ V}$).
4. Jika seluruh nilai tegangan tepat, matikan adaptor, pasang modul ESP32-C3 SuperMini ke socket, dan hidupkan kembali untuk pengujian siaran UDP 4Hz di terminal workstation.
