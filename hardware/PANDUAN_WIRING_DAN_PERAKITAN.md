# Panduan Wiring & Perakitan Mekatronika BCO Sentry Node v1.1

> **Sistem**: Blackout Contingency Orchestrator (BCO) — Hardware Sensor Layer  
> **Modul**: BCO Mains Sense & UDP Sentry Node  
> **Target MCU**: ESP32-C3 SuperMini (Socket DIP-16)  
> **Media Perakitan**: Double-Sided FR4 Perfboard (Grid 2.54 mm / 0.1", Basis 5x7 cm)  
> **Kotak Proyek**: ABS Enclosure Model X5 ($60 \times 36 \times 25\text{ mm}$, Rongga Dalam $54 \times 30\text{ mm}$)  
> **Revisi**: v1.1 (Pre-Diode Fast Voltage Collapse & 3V3-GND Fault Isolation)  
> **Tanggal Rilis**: 2026-10-31  

---

## 1. Ringkasan Eksekutif & Parameter Mekatronika (v1.1)

BCO Sentry Node adalah perangkat keras sensor pemantau tegangan jala-jala listrik PLN yang berfungsi memancarkan paket denyut jantung UDP 4Hz (`port 50505`) ke workstation AM5 (`GOLDENRATIO1618`). Begitu pemadaman listrik terjadi, modul mendeteksi penurunan tegangan ADC seketika secara *fast-path* dan memancarkan paket darurat `MAINS_FAIL` sebelum kehilangan daya total, memicu orkestrasi kontingensi di PC.

### Perbaikan Rekayasa Kritis pada Revisi v1.1:
1. **Sadapan Pre-Diode ($R_1$ Pre-D1)**: Kaki atas resistor pembagi $R_1$ mengambil daya langsung dari masukan mentah sebelum dioda penyearah $D_1$ (Pre-Diode $V_{in} = 5.00\text{ VDC}$). Hal ini memastikan bahwa begitu listrik PLN padam, tegangan divider jatuh seketika ke $0.00\text{ V}$ dalam orde mikrodetik tanpa tertahan (*no holdup delay*) oleh pelepasan muatan kapasitor perata bulk $C_1$ ($100\mu\text{F}$).
2. **Relokasi $D_2$ & Isolasi Mutlak GND vs 3.3V**: Dioda penjepit $D_2$ (1N4148) dipindahkan sepenuhnya ke kolom **X13** (Anoda pada **X13, Y3** dan Katoda pada **X13, Y4** yang langsung masuk ke Pin 3 MCU 3.3V). Solder bridge Trace 4 antara (X12, Y4) dan (X13, Y4) **dihapus total**. Pad **(X12, Y4)** murni terhubung ke Pin 2 GND MCU dan Common Ground Bus ($0.00\text{ }\Omega$ ke Ground), mengeliminasi risiko hubung singkat internal LDO 3.3V ke Ground.

### Spesifikasi Karakteristik Elektrikal:
- **Tegangan Masukan Mentah ($V_{in}$)**: 5.00 VDC (Adaptor dinding USB 5V non-UPS).
- **Proteksi Polaritas Terbalik**: Dioda Schottky 1N5819 ($V_F \approx 0.35\text{ V}$, $I_{max} = 1.0\text{ A}$).
- **Tegangan Rel Internal ($V_{rail}$)**: $\approx 4.65\text{ VDC}$ (Tegangan setelah D1 menyuplai $C_1, C_2, R_{\text{LED}}$, dan Pin 1 MCU).
- **Pembagi Tegangan Grid Sense ($R_1 / R_2$)**:
  - $R_1 = 10\text{ k}\Omega$ (1% Metal Film), $R_2 = 18\text{ k}\Omega$ (1% Metal Film).
  - Rasio Pembagi: $\alpha = \frac{R_2}{R_1 + R_2} = \frac{18}{28} \approx \mathbf{0.6429}$.
  - Tegangan Nominal ADC ($V_{ADC}$): $5.00\text{ V} \times 0.6429 = \mathbf{3.214\text{ VDC}}$.
  - Margin Headroom ke 3.3V: $3.300\text{ V} - 3.214\text{ V} = \mathbf{0.086\text{ V}}$ ($86\text{ mV}$, aman di dalam batas tegangan kerja 3.3V I/O domain ESP32-C3).
- **Filter Frekuensi Rendah (Low-Pass Filter)**:
  - Resistansi Thevenin ($R_{th}$): $R_1 \parallel R_2 = \frac{10 \times 18}{28}\text{ k}\Omega \approx 6.429\text{ k}\Omega$.
  - Kapasitor Filter ($C_3$): $100\text{ nF}$ MLCC keramik.
  - Frekuensi Cutoff ($f_c$): $\frac{1}{2\pi \times 6428.6 \times 100 \times 10^{-9}} \approx \mathbf{247.6\text{ Hz}}$ (Meredam ripple AC 50/100 Hz dan derau switching RF Wi-Fi).
- **Proteksi Tegangan Lebih (Clamping)**: Dioda 1N4148 menjepit lonjakan tegangan transient pin GPIO 2 ke rel 3.3V ($V_{clamp} = 3.3\text{ V} + 0.6\text{ V} \approx 3.9\text{ V}$).
- **Konsumsi Arus LED Daya**: $\approx 2.55\text{ mA}$ via resistor pembatas $1\text{ k}\Omega$ dari rel terproteksi +5V.

---

## 2. Bill of Materials (BOM) Lengkap

| No | RefDes | Nilai / Kode Komponen | Deskripsi & Toleransi | Footprint / Package | Qty | Fungsi pada Sirkuit |
|:---:|:---|:---|:---|:---|:---:|:---|
| 1 | **U1** | ESP32-C3 SuperMini | RISC-V 160MHz, Wi-Fi/BLE, 4MB Flash | Modul DIP-16 (Pitch 2.54mm) | 1 | Unit pemroses & pemancar UDP 4Hz |
| 2 | **J1** | KF301-2P (5.08mm) | Terminal Blok Baut 2-Pin Biru | THT Pitch 5.08mm | 1 | Terminal masukan kabel daya 5V adaptor |
| 3 | **D1** | 1N5819 | Dioda Schottky 40V 1A ($V_F \approx 0.35\text{V}$) | DO-41 Axial | 1 | Proteksi polaritas terbalik rel internal +5V |
| 4 | **D2** | 1N4148 | Dioda Fast Switching 100V 150mA | DO-35 Glass Axial | 1 | Clamping tegangan GPIO 2 ke rel 3.3V (Relokasi X13) |
| 5 | **C1** | 100µF 16V (atau 25V) | Kapasitor Elektrolit Aluminium Radial | Radial Ø6.3mm Pitch 2.5mm | 1 | Bulk decoupling & penyerap ripple daya |
| 6 | **C2** | 100nF (0.1µF) 50V | Kapasitor Keramik MLCC (Kode: 104) | Radial Pitch 2.54mm | 1 | Bypass frekuensi tinggi rel daya +5V |
| 7 | **C3** | 100nF (0.1µF) 50V | Kapasitor Keramik MLCC (Kode: 104) | Radial Pitch 2.54mm | 1 | Filter derau frekuensi rendah pada ADC |
| 8 | **R1** | 10 kΩ (1%) | Resistor Metal Film 1/4W (Cokelat-Hitam-Hitam-Merah-Cokelat) | Axial DIN 0207 | 1 | Lengan atas pembagi tegangan (Pre-D1 Vin) |
| 9 | **R2** | 18 kΩ (1%) | Resistor Metal Film 1/4W (Cokelat-Abu2-Hitam-Merah-Cokelat) | Axial DIN 0207 | 1 | Lengan bawah pembagi tegangan sense |
| 10 | **R_LED** | 1 kΩ (5% / 1%) | Resistor Metal/Carbon 1/4W (Cokelat-Hitam-Merah-Emas) | Axial DIN 0207 | 1 | Pembatas arus LED daya |
| 11 | **LED1** | Hijau 3mm | LED Indikator Intensitas Tinggi ($V_F \approx 2.1\text{V}$) | Radial LED 3mm T-1 | 1 | Indikator visual kehadiran daya AC |
| 12 | **HDR1-2**| Female Header 1x8 | Header Lubang Jarum Lurus Pitch 2.54mm | 1x8 Single Row Female | 2 | Dudukan socket modul ESP32-C3 |
| 13 | **PCB** | Double-Sided FR4 | Perfboard matriks tembaga berlapis timah | Basis 5x7 cm (Potong ke 50x30 mm) | 1 | Papan sirkuit perakitan mekatronika |
| 14 | **BOX** | Enclosure ABS X5 | Kotak proyek plastik dengan sekrup | $60 \times 36 \times 25\text{ mm}$ | 1 | Kotak pelindung sirkuit akhir |

---

## 3. Matriks Koordinat Penempatan Komponen (Perfboard Top View)

Sistem koordinat menggunakan area aktif matriks 19 kolom x 11 baris yang dipusatkan (*centered*) pada grid 2.54 mm:
- **Sumbu Horisontal**: Kolom **X1** sampai **X19** (dari kiri ke kanan).
- **Sumbu Vertikal**: Baris **Y1** sampai **Y11** (dari bawah ke atas).

```
        X1  X2  X3  X4  X5  X6  X7  X8  X9  X10 X11 X12 X13 X14 X15 X16 X17 X18 X19
    Y1   .   .   .   .   .   .   .   .   .  [R2-] .   .   .   .   .   .   .   .   .
    Y2   .   .   .   .   .   .   .   .   .   .  [C3-] .   .   .   .   .   .   .   .
    Y3   .   .   .   .   .   .   .   .  [R1-][R2+][C3+]  .  [D2A] .   .  [IO2] .   .
    Y4   .   .  [R1+] .   .   .   .   .   .   .  [5V][GND][3V3][IO0][IO1][IO2][IO3][IO4] (Header A)
    Y5   .  [J1:1][D1A] .  [D1K][C1+][C2+][RL+] .   .   .   .   .   .   .   .   .   .
    Y6   .   .   .   .   .   .   .  [RL-][L1+] .   .   .   .   .   .   .   .   .   .
    Y7   .  [J1:2] .   .   .  [C1-][C2-][L1-] .   .   .   .   .   .   .   .   .   .
    Y8   .   .   .   .   .   .   .   .   .   .   .   .   .   .   .   .   .   .   .
    Y9   .   .   .   .   .   .   .   .   .   .   .   .   .   .   .   .   .   .   .
    Y10  .   .   .   .   .   .   .   .   .   .  [TX][RX][I10][IO9][IO8][IO7][IO6][IO5] (Header B)
    Y11  .   .   .   .   .   .   .   .   .   .   .   .   .   .   .   .   .   .   .
```

### Rincian Penempatan Kaki Komponen:
1. **J1 (KF301-2P)**:
   - Pin 1 ($V_{in}$ +5V Masukan Adaptor): **X2, Y5**
   - Pin 2 (GND Masukan Adaptor): **X2, Y7**
   - Badan konektor menempati X1 sampai X3, terminal sekrup menghadap ke luar kiri (X1).
2. **D1 (1N5819 Schottky Diode)**:
   - Anoda: **X3, Y5** (terhubung langsung ke J1 Pin 1)
   - Katoda: **X5, Y5** (gelang perak katoda menghadap ke kanan menuju rel +5V terproteksi)
3. **R1 (10kΩ 1% Metal Film — Pre-D1 Sensing)**:
   - Kaki 1 (Pre-D1 Vin): **X3, Y4** (dihubungkan via solder bridge ke terminal J1:1 / Anoda D1 di X3, Y5)
   - Kaki 2 (ADC Sense Node): **X9, Y3** (masuk ke bus sense horisontal Y3)
4. **C1 (100µF 16V Elco Radial)**:
   - Kaki Positif (+): **X6, Y5**
   - Kaki Negatif (-): **X6, Y7** (garis putih negatif menghadap ke Y7)
5. **C2 (100nF Ceramic MLCC)**:
   - Kaki 1 (+5V Protected): **X7, Y5**
   - Kaki 2 (GND): **X7, Y7**
6. **R_LED (1kΩ 1/4W)**:
   - Kaki 1 (+5V Protected): **X8, Y5**
   - Kaki 2 (Intermediat LED): **X8, Y6**
7. **LED1 (Hijau 3mm)**:
   - Anoda (+): **X8, Y6**
   - Katoda (-) [Sisi Datar]: **X8, Y7**
8. **R2 (18kΩ 1% Metal Film)**:
   - Kaki 1 (ADC Sense Node): **X10, Y3**
   - Kaki 2 (GND): **X10, Y1**
9. **C3 (100nF Ceramic MLCC Filter)**:
   - Kaki 1 (ADC Sense Node): **X11, Y3**
   - Kaki 2 (GND): **X11, Y2**
10. **D2 (1N4148 Fast Diode Clamp — Relokasi X13)**:
    - Anoda: **X13, Y3** (terhubung ke ADC Sense Bus)
    - Katoda (Gelang Hitam): **X13, Y4** (langsung menancap ke socket Pin 3 MCU 3.3V)
11. **Header Socket ESP32-C3 SuperMini**:
    - **Header A (Baris Y4, Kolom X11 sampai X18)**:
      * Pin 1 (5V Vin): **X11, Y4**
      * Pin 2 (GND): **X12, Y4** (TERISOLASI MURNI DARI 3V3 — 0 Ohm ke Common GND)
      * Pin 3 (3V3): **X13, Y4** (Dihuni bersama oleh Katoda D2)
      * Pin 4 (GPIO0): **X14, Y4** (NC / No Connect)
      * Pin 5 (GPIO1): **X15, Y4** (NC / No Connect)
      * Pin 6 (GPIO2 / ADC): **X16, Y4** (Terhubung ke ADC Sense Bus)
      * Pin 7 (GPIO3): **X17, Y4** (NC / No Connect)
      * Pin 8 (GPIO4): **X18, Y4** (NC / No Connect)
    - **Header B (Baris Y10, Kolom X11 sampai X18)**:
      * Pin 9 (GPIO5) sampai Pin 16 (TX): **X18..X11, Y10** (Semua NC)
    - Orientasi port USB-C modul ESP32-C3 menghadap ke sisi kanan (X19).

---

## 4. Panduan Jalur Solder Bawah (Bottom Copper Solder Bridge Traces)

Seluruh interkoneksi sirkuit pada sisi bawah papan (Bottom Copper) diselesaikan secara efisien tanpa kawat jumper layang (*zero flying jumper wires*).

```mermaid
flowchart LR
    subgraph PRE_D1 [Pre-Diode Sense Branch]
        J1_1["J1:1 Vin (X2, Y5)"] -->|Bridge| D1_A["D1 Anode (X3, Y5)"]
        D1_A -->|Bridge| R1_TOP["R1 Top Leg (X3, Y4)"]
    end

    subgraph POST_D1 [Post-Diode Protected Rail]
        D1_K["D1 Cathode (X5, Y5)"] -->|Trace| BUS_5V["+5V Bus (X5..X8, Y5)"]
        BUS_5V -->|Bridge| MCU_5V["MCU Pin 1 5V (X11, Y4)"]
    end

    subgraph SENSE_BUS [ADC Sense Bus Y3]
        R1_BOT["R1 Low Leg (X9, Y3)"] --- R2_TOP["R2 Top (X10, Y3)"]
        R2_TOP --- C3_TOP["C3 Top (X11, Y3)"]
        C3_TOP --- D2_A["D2 Anode (X13, Y3)"]
        D2_A -->|Trace to X16, Y4| MCU_IO2["MCU Pin 6 GPIO 2"]
    end
```

### Arsitektur Jalur Utama (Traces):
1. **Jalur Pre-D1 Vin Tap (Warna Oranye / Merah)**:
   - Solder bridge dari **(X2, Y5)** ke **(X3, Y5)** [Terminal J1:1 ke Anoda D1].
   - Solder bridge vertikal dari **(X3, Y5)** ke **(X3, Y4)** [Menghubungkan masukan Pre-D1 langsung ke kaki atas R1].
2. **Jalur Rel +5V Daya Terproteksi Pasca-D1 (Warna Merah)**:
   - Solder bridge horisontal dari **(X5, Y5)** ke **(X8, Y5)** [Menghubungkan Katoda D1, C1+, C2+, dan R_LED+].
   - Solder bridge belokan dari **(X8, Y5)** ke **(X11, Y5)** lalu naik ke **(X11, Y4)** [Menghubungkan Rel +5V ke Pin 1 ESP32-C3].
   - *Catatan Penting*: Pad (X9, Y5) dibiarkan kosong, tidak terhubung ke rel daya.
3. **Jalur Rel Ground Bersama / Common GND (Warna Biru)**:
   - **Trace 2A (Main Star Common GND Bus)**: Solder bridge horisontal dari **(X2, Y7)** melintasi C1-, C2-, LED1-, berlanjut ke **(X12, Y7)** lalu turun ke **(X12, Y4)** [Menghubungkan Ground ke Pin 2 ESP32-C3]. Pad **(X12, Y4)** murni terhubung ke Ground (0.00Ω). Dilarang keras membuat jembatan timah ke X13!
   - **Trace 2B (Sense GND Return via Jalur Luar X1)**: Dari **(X2, Y7)** berbelok ke kiri menuju **(X1, Y7)**, turun menyusuri kolom terluar X1 hingga **(X1, Y1)**, lalu belok ke kanan menyusuri baris Y1 menuju **(X10, Y1)** [Ground untuk R2] dan naik ke **(X11, Y2)** [Ground untuk C3]. Topologi jalur luar ini mengeliminasi total risiko tabrakan/hubung singkat ke bus ADC di baris Y3.
4. **Jalur Sense Node GPIO 2 ADC (Warna Hijau)**:
   - Solder bridge horisontal pada Baris Y3 dari **(X9, Y3)** melintasi **(X10, Y3)**, **(X11, Y3)**, hingga **(X13, Y3)** [Menghubungkan R1, R2, C3, dan Anoda D2].
   - Solder bridge lintasan dari **(X13, Y3)** diteruskan ke kanan menuju **(X16, Y3)** lalu naik/turun ke **(X16, Y4)** [Menghubungkan Sense Node ke Pin 6 GPIO 2 ESP32-C3].
5. **Jalur Clamping 3.3V (Trace 4 Ditiadakan)**:
   - D2 Katoda berada langsung di **(X13, Y4)** (Pin 3 3.3V).
   - Jembatan timah lama antara X12 dan X13 **DIHAPUS TOTAL**.

---

## 5. Tabel Interkoneksi Netlist Pin-by-Pin (Point-to-Point)

| Nama Net (Jaringan) | Titik Awal / Komponen Asal | Titik Tujuan / Titik Interkoneksi | Catatan Sinyal & Tegangan |
|:---|:---|:---|:---|
| **NET_VIN_PRE_D1** | J1 Pin 1 (X2, Y5) | D1 Anoda (X3, Y5), R1 Kaki Atas (X3, Y4) | Masukan mentah 5.00V dari adaptor PLN (Respons jatuh instan < 1ms) |
| **NET_GND_MAIN** | J1 Pin 2 (X2, Y7) | C1(-) [X6,Y7], C2(-) [X7,Y7], LED1(-) [X8,Y7], R2(-) [X10,Y1], C3(-) [X11,Y2], U1 Pin 2 [X12,Y4] | Rel referensi bersama 0V (Star Ground, 0.00 Ohm ke U1 Pin 2) |
| **NET_5V_PROTECTED** | D1 Katoda (X5, Y5) | C1(+) [X6,Y5], C2(+) [X7,Y5], R_LED(+) [X8,Y5], U1 Pin 1 [X11,Y4] | Rel daya internal terproteksi $\approx 4.65\text{ VDC}$ |
| **NET_LED_ANODE** | R_LED Pin 2 (X8, Y6) | LED1 Anoda (X8, Y6) | Sinyal intermediat pembatas arus LED |
| **NET_ADC_SENSE** | R1 Kaki Bawah (X9, Y3) | R2(+) [X10,Y3], C3(+) [X11,Y3], D2 Anoda [X13,Y3], U1 Pin 6 [X16,Y4] | Sinyal pembagi tegangan sense $\approx 3.214\text{ VDC}$ ($5.00 \times 18/28$) |
| **NET_3V3_CLAMP** | D2 Katoda (X13, Y4) | U1 Pin 3 (X13, Y4) | Rel penjepit proteksi tegangan lebih ke 3.3V LDO |

---

## 6. Protokol Uji Keselamatan Dingin (Cold Test Protocol)

> [!CAUTION]
> **ATURAN MUTLAK KESELAMATAN SEBELUM ENERGIZATION**:  
> Dilarang keras menghubungkan modul ke adaptor listrik dinding atau memasang IC ESP32-C3 SuperMini ke socket SEBELUM seluruh uji dingin (Cold Test) pada bab ini memperoleh hasil **100% LULUS (PASS)**!

### Langkah 1: Uji Isolasi & Hubung Singkat (Short Circuit Test)
Setel multimeter ke mode pengukuran Resistansi ($\Omega / \text{M}\Omega$):
- **Uji 1A (Vin ke GND)**:
  - Probe merah di J1 Pin 1, probe hitam di J1 Pin 2.
  - *Hasil*: Resistansi naik hingga $\mathbf{> 500\text{ k}\Omega}$ atau $\text{OL}$. Beeper tidak boleh berbunyi.
- **Uji 1B (Rel 5V Terproteksi ke GND)**:
  - Probe merah di Katoda D1 (X5, Y5), probe hitam di GND (X2, Y7).
  - *Hasil*: Resistansi $> 1\text{ M}\Omega$ (karena R1 tidak lagi terhubung ke rel terproteksi ini).
- **Uji 1C (Pin GPIO 2 ke GND)**:
  - Probe merah di X16, Y4 (Pin 6 socket), probe hitam di GND.
  - *Hasil*: Resistansi terbaca persis $\mathbf{18.0\text{ k}\Omega \pm 1\%}$ ($R_2$).
- **Uji 1D (Pin 3.3V ke GND — UJI KRITIS ISOLASI)**:
  - Probe merah di X13, Y4 (Pin 3 socket), probe hitam di GND (X12, Y4).
  - *Hasil Mutlak*: Resistansi $\text{OL}$ atau $\mathbf{> 1\text{ M}\Omega}$.  
  - *Kriteria Gagal Fatal*: Jika resistansi $0\text{ }\Omega$ atau beeper berbunyi, segera periksa pad (X12, Y4) dan (X13, Y4). Pastikan tidak ada serpihan timah yang menjembatani kedua pad!

---

### Langkah 2: Uji Integritas & Polaritas Dioda (Diode Test)
Setel multimeter ke mode Uji Dioda ($\rightarrow|-$):
- **Uji D1 (1N5819 Schottky)**:
  - Merah di Anoda (X3, Y5), hitam di Katoda (X5, Y5): Terbaca $\mathbf{0.25 - 0.38\text{ V}}$. Balik: $\text{OL}$.
- **Uji D2 (1N4148 Fast Silicon)**:
  - Merah di Anoda (X13, Y3), hitam di Katoda (X13, Y4): Terbaca $\mathbf{0.55 - 0.70\text{ V}}$. Balik: $\text{OL}$.
- **Uji LED1 Indikator Hijau**:
  - Merah di X8, Y6 (Anoda), hitam di X8, Y7 (Katoda): LED menyala redup dan terbaca $\mathbf{1.9 - 2.2\text{ V}}$.

---

### Langkah 3: Uji Daya Terbatas Tanpa MCU (Dry Power-On Test)
1. Pastikan modul ESP32-C3 **BELUM DIPASANG** pada socket female header.
2. Hubungkan adaptor 5.0V ke terminal J1 (Pin 1 = +5V, Pin 2 = GND).
3. **Pengukuran Tegangan DC**:
   - Ukur tegangan pada Katoda D1 (X5, Y5): Terbaca $\mathbf{4.60\text{ V} - 4.75\text{ VDC}}$.
   - Ukur tegangan pada Socket Pin 6 (GPIO 2, X16, Y4): Terbaca $\mathbf{3.15\text{ V} - 3.25\text{ VDC}}$ (Nominal $3.214\text{ V}$).
   - Ukur tegangan pada Socket Pin 1 (5V, X11, Y4): Terbaca $\mathbf{4.60\text{ V} - 4.75\text{ VDC}}$.
   - Ukur tegangan pada Socket Pin 3 (3V3, X13, Y4): Terbaca $\mathbf{0.00\text{ VDC}}$ (karena LDO MCU belum terpasang).

---

## 7. Pemasangan Modul & Uji Operasional Penuh

1. Putuskan daya adaptor dari terminal J1.
2. Tancapkan modul ESP32-C3 SuperMini ke dalam socket female header secara presisi:
   - Pin 1 modul (5V) masuk ke lubang socket **X11, Y4**.
   - Port USB-C menghadap ke arah kanan papan (X19).
3. Nyalakan adaptor 5.0V. Modul akan menyiarkan paket heartbeat 4Hz via UDP 50505.
4. Uji simulasi pemadaman: Cabut adaptor PLN secara mendadak. Amati via oscilloscope/serial bahwa paket `MAINS_FAIL` terpancar seketika sebelum modul padam.

---

## 8. Protokol Pemusatan Layout & Pemotongan PCB Pasca-Pengujian

Untuk memastikan perfboard dapat masuk dengan sempurna ke dalam kotak ABS Model X5 ($60.0 \times 36.0 \times 25.0\text{ mm}$ dengan rongga dalam bersih $54.0 \times 30.0 \times 20.0\text{ mm}$):

### Prosedur Pemotongan FR4 Terstandar:
1. **Acuan Garis Potong (Cutting Guide Line)**:
   - Gunakan garis batas amber pada diagram tata letak berukuran **$50.0\text{ mm} \times 30.0\text{ mm}$** yang berpusat pada koordinat $(X_{10}, Y_6)$.
   - Area potong ini mencakup seluruh matriks aktif 19 kolom x 11 baris ($48.26 \times 27.94\text{ mm}$) dengan sisa margin keliling $\approx 0.87\text{ mm}$ hingga $1.03\text{ mm}$.
2. **Peralatan Pemotongan**:
   - Gunakan gergaji PCB mini berlian (*diamond mini saw*) atau *rotary tool* (Dremel) dengan mata potong resin berkekuatan tinggi pada kecepatan sedang.
   - Alternatif: Gunakan penggores akrilik/kaca tungsten carbide untuk mencetak alur pada kedua sisi papan, kemudian lakukan pematahan bersih (*snap scoring method*) dengan bantuan penjepit ragum datar.
3. **Pembersihan Tepi & Chamfer Sudut**:
   - Amplas halus seluruh tepi potongan menggunakan amplas grit 400 untuk membuang serat kaca (*fiberglass dust*) dan burr tembaga.
   - Buat chamfer sudut $45^\circ$ sebesar $2.0 \times 2.0\text{ mm}$ pada keempat sudut papan untuk memberi ruang bebas tiang sekrup enclosure ABS Box X5.
4. **Pemasangan Akhir**:
   - Masukkan papan ke dalam kotak ABS X5. Pastikan konektor KF301-2P pas sejajar dengan lubang samping $\varnothing 5.5\text{ mm}$ dan port USB-C sejajar dengan slot kanan $10 \times 4\text{ mm}$.
   - Kencangkan 4 sekrup penutup kotak ABS X5. Modul BCO Sentry Node siap beroperasi penuh 24/7.
