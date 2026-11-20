# Spesifikasi Teknis CAD Mekanikal & Pola Pengeboran Casing BCO Sentry Node v1.0

> **Dokumen**: BCO-SPEC-MEC-004  
> **Revisi**: 1.0  
> **Model Casing Utama**: ABS Enclosure Model X5 ($60.0 \times 36.0 \times 25.0\text{ mm}$)  
> **Model Alternatif (Full Board)**: ABS Enclosure Model X6 ($75.0 \times 54.0 \times 27.0\text{ mm}$)  
> **Tanggal Rilis**: 2026-10-31  

---

## 1. Analisis Kesesuaian Dimensi (Dimensional Compatibility)

### 1.1 Kotak Proyek ABS Model X5 (Pilihan Utama — Form Factor Ringkas)
- **Dimensi Eksternal**: $60.0\text{ mm (Panjang)} \times 36.0\text{ mm (Lebar)} \times 25.0\text{ mm (Tinggi)}$.
- **Rongga Internal Bersih**: $54.0\text{ mm} \times 30.0\text{ mm} \times 20.0\text{ mm}$.
- **Tebal Dinding Plastik**: $3.0\text{ mm}$ (dinding samping), $2.5\text{ mm}$ (dasar), $2.0\text{ mm}$ (tutup).
- **Dimensi Potong Perfboard FR4**: $19\text{ lubang} \times 11\text{ lubang} = \mathbf{48.26 \times 27.94\text{ mm}}$ (dibulatkan menjadi $48.0 \times 28.0\text{ mm}$).
- **Chamfer Sudut Papan**: Sudut dipotong chamfer $2.0 \times 2.0\text{ mm}$ ($45^\circ$) untuk memberikan ruang bebas pada tiang baut penutup $M2.5$.
- **Margin Keamanan Keliling**: Tersedia ruang bebas $\approx 3.0\text{ mm}$ memanjang dan $\approx 1.0\text{ mm}$ melebar, menjamin papan tidak terjepit dinding casing saat terjadi ekspansi termal.

### 1.2 Kotak Proyek ABS Model X6 (Pilihan Alternatif — Eksperimen Tanpa Potong)
- Digunakan jika perakit ingin menggunakan papan matriks FR4 standar utuh $50 \times 70\text{ mm}$ tanpa pemotongan gergaji.
- **Dimensi Eksternal**: $75.0 \times 54.0 \times 27.0\text{ mm}$.
- **Rongga Internal**: $69.0 \times 48.0 \times 22.0\text{ mm}$ (Papan $50 \times 70\text{ mm}$ cukup dikikir tepinya $\approx 1\text{ mm}$ pada sisi $50\text{ mm}$).

---

## 2. Diagram & Tabel Tumpukan Vertikal (Z-Axis Stackup Clearance)

Ruang ketinggian bersih internal kotak ABS X5 adalah **$20.0\text{ mm}$** dari lantai dasar ke atap penutup:

| Sub-Tumpukan / Komponen | Ketinggian Elemen | Akumulasi Z-Axis | Ruang Bebas ke Atap ($20.0\text{ mm}$) | Status Verifikasi |
|:---|:---:|:---:|:---:|:---:|
| **Lantai Dasar Casing ABS** | $0.00\text{ mm}$ | $0.00\text{ mm}$ | $20.00\text{ mm}$ | Acuan Referensi |
| **Papan Perfboard FR4** | $1.60\text{ mm}$ | $1.60\text{ mm}$ | $18.40\text{ mm}$ | PASS |
| **Socket Female Header 1x8** | $8.50\text{ mm}$ | $10.10\text{ mm}$ | $9.90\text{ mm}$ | PASS |
| **Modul ESP32-C3 SuperMini** | $3.60\text{ mm}$ | **$13.70\text{ mm}$** | **$+6.30\text{ mm}$** | **CLEARANCE BESAR (PASS)** |
| **Kapasitor Elco C1 (100µF 16V)**| $11.00\text{ mm}$ | **$12.60\text{ mm}$** | **$+7.40\text{ mm}$** | **PASS** |
| **Terminal Blok KF301-2P** | $10.00\text{ mm}$ | **$11.60\text{ mm}$** | **$+8.40\text{ mm}$** | **PASS** |
| **LED Indikator 3mm (LED1)** | $5.30\text{ mm}$ | **$6.90\text{ mm}$** | Menghadap lubang intip | **PASS** |

> [!NOTE]
> **Kesimpulan Ketinggian**: Komponen puncak tertinggi adalah modul ESP32-C3 di atas socket header ($Z = 13.7\text{ mm}$). Tersisa margin keamanan bebas vertikal sebesar **$6.3\text{ mm}$**, sehingga tutup casing dapat dikencangkan rapat tanpa menekan komponen atau merusak solderan.

---

## 3. Pola Pengeboran & Bukaan Casing (Drill Template)

Terapkan Opsi 3 (*Dual-Access Blueprint*):

1. **Bukaan Dinding Kiri — Kabel DC Masuk (Terminal KF301-2P)**:
   - Jenis: Lubang bor bundar.
   - Diameter: $\varnothing 5.5\text{ mm}$ (mentoleransi kabel USB 2-inti standar $\varnothing 3.5 - 4.5\text{ mm}$).
   - Koordinat Pusat: $X = 6.0\text{ mm}$ dari tepi luar belakang, $Z = 8.0\text{ mm}$ dari dasar casing.
2. **Bukaan Dinding Kanan — Port USB-C Modul ESP32-C3**:
   - Jenis: Slot persegi panjang dengan radius sudut $R = 1.0\text{ mm}$.
   - Dimensi: $10.0\text{ mm (Lebar)} \times 4.0\text{ mm (Tinggi)}$.
   - Koordinat Pusat: Berada pada garis tengah sumbu soket USB-C modul ($Z = 11.5\text{ mm}$ dari dasar casing).
3. **Bukaan Tutup Atas — Lubang Intip LED Hijau Daya**:
   - Jenis: Lubang bor tembus bundar.
   - Diameter: $\varnothing 3.2\text{ mm}$ (dapat dipasang *light pipe* akrilik atau dibiarkan terbuka).
   - Koordinat: Sejajar tegak lurus di atas kubah LED1.
