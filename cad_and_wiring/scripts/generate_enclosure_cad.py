"""
generate_enclosure_cad.py
========================================================================================
Blackout Contingency Orchestrator (BCO) — Mechanical Enclosure CAD & Drilling Blueprint
Drawing Designation : BCO-DWG-MEC-004 (Sheet 4 OF 4)
Target Output       : 
  - cad_and_wiring/enclosure_cad/BCO_ENCLOSURE_CAD_v1.0.svg
  - cad_and_wiring/enclosure_cad/BCO_ENCLOSURE_CAD_v1.dxf
  - cad_and_wiring/enclosure_cad/BCO_ENCLOSURE_CAD_v1.0.md
========================================================================================
"""

from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patches as patches
import ezdxf

ENCLOSURE_DIR = Path(r"C:\Antigravity\BCO-CONTINGENCY\cad_and_wiring\enclosure_cad")
ENCLOSURE_DIR.mkdir(parents=True, exist_ok=True)

def generate_dxf(dxf_path):
    print("  - Generating 2D DXF CAD Blueprint (AutoCAD / SolidWorks standard)...")
    doc = ezdxf.new("R2010", setup=True)
    doc.header["$INSUNITS"] = 4      # Millimeter
    doc.header["$MEASUREMENT"] = 1   # Metric
    
    # Layer Definitions
    doc.layers.add(name="OUTLINE", color=7)       # White / Black
    doc.layers.add(name="INTERNAL_CAVITY", color=8)# Grey
    doc.layers.add(name="PCB_OUTLINE", color=3)   # Green
    doc.layers.add(name="DRILL_HOLES", color=1)   # Red
    doc.layers.add(name="DIMENSIONS", color=5)    # Blue
    doc.layers.add(name="TEXT_NOTES", color=2)    # Yellow
    
    msp = doc.modelspace()
    
    # -------------------------------------------------------------------------
    # TOP VIEW (Center at X=0, Y=0)
    # -------------------------------------------------------------------------
    # Outer Box (60 x 36 mm)
    msp.add_lwpolyline([(-30, -18), (30, -18), (30, 18), (-30, 18)], close=True, dxfattribs={"layer": "OUTLINE"})
    # Inner Cavity (54 x 30 mm)
    msp.add_lwpolyline([(-27, -15), (27, -15), (27, 15), (-27, 15)], close=True, dxfattribs={"layer": "INTERNAL_CAVITY"})
    
    # PCB Outline (48 x 28 mm with 2x2mm 45 deg chamfers)
    c = 2.0
    pcb_pts = [
        (-24 + c, -14), (24 - c, -14), (24, -14 + c),
        (24, 14 - c), (24 - c, 14), (-24 + c, 14),
        (-24, 14 - c), (-24, -14 + c)
    ]
    msp.add_lwpolyline(pcb_pts, close=True, dxfattribs={"layer": "PCB_OUTLINE"})
    
    # 4x Screw Boss Standoffs (Ø4.0mm outer, Ø2.0mm pilot hole)
    for bx, by in [(-25, -13), (25, -13), (25, 13), (-25, 13)]:
        msp.add_circle((bx, by), radius=2.0, dxfattribs={"layer": "OUTLINE"})
        msp.add_circle((bx, by), radius=1.0, dxfattribs={"layer": "DRILL_HOLES"})
        
    # Top Lid LED Peek Hole (Ø3.2mm at X=-8.0, Y=3.0)
    msp.add_circle((-8.0, 3.0), radius=1.6, dxfattribs={"layer": "DRILL_HOLES"})
    msp.add_text("LED PEEK HOLE DIA 3.2mm", height=1.2, dxfattribs={"layer": "TEXT_NOTES"}).set_placement((-8.0, 5.0))
    
    # -------------------------------------------------------------------------
    # FRONT VIEW (Center at X=0, Y=-45)
    # -------------------------------------------------------------------------
    # Box Front (60 x 25 mm)
    msp.add_lwpolyline([(-30, -57.5), (30, -57.5), (30, -32.5), (-30, -32.5)], close=True, dxfattribs={"layer": "OUTLINE"})
    # Parting Line (Lid joint at Z=20mm, Y = -37.5)
    msp.add_line((-30, -37.5), (30, -37.5), dxfattribs={"layer": "INTERNAL_CAVITY"})
    
    # Left Side DC Cable Drill Hole (Ø5.5mm at X=-25.0, Y=-49.5)
    msp.add_circle((-25.0, -49.5), radius=2.75, dxfattribs={"layer": "DRILL_HOLES"})
    msp.add_text("DC CABLE DRILL DIA 5.5mm", height=1.2, dxfattribs={"layer": "TEXT_NOTES"}).set_placement((-25.0, -45.5))
    
    # Right Side USB-C Slot (10 x 4 mm centered at X=24.0, Y=-46.0)
    msp.add_lwpolyline([(19, -48), (29, -48), (29, -44), (19, -44)], close=True, dxfattribs={"layer": "DRILL_HOLES"})
    msp.add_text("USB-C SLOT 10x4mm", height=1.2, dxfattribs={"layer": "TEXT_NOTES"}).set_placement((19, -42.5))
    
    # Save DXF
    doc.saveas(str(dxf_path))
    print(f"  [OK] Saved DXF : {dxf_path} ({dxf_path.stat().st_size} bytes)")

def generate_svg(svg_path):
    print("  - Generating Orthogonal 3-View Blueprint & Z-Stackup SVG...")
    fig, ax = plt.subplots(figsize=(16, 12), dpi=300)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis('off')
    
    # Outer Border
    ax.add_patch(patches.Rectangle((1, 1), 98, 98, fill=False, edgecolor='#37474F', linewidth=1.8))
    
    # Title Banner
    ax.add_patch(patches.Rectangle((1, 93), 98, 6, facecolor='#263238', edgecolor='none'))
    ax.text(50, 96, "BCO SENTRY NODE — CETAK BIRU CAD ENCLOSURE & DRILLING BLUEPRINT",
            color='white', fontsize=12, fontweight='bold', ha='center', va='center')
    
    # -------------------------------------------------------------------------
    # 1. TOP VIEW (PANDANGAN ATAS) - Left Side (X: 5 to 50, Y: 48 to 90)
    # -------------------------------------------------------------------------
    tv_cx, tv_cy = 28, 70
    w_out, h_out = 44, 26.4 # scaled 60 x 36 mm (scale ~0.73)
    w_in, h_in = 39.6, 22.0  # 54 x 30 mm
    
    # Box Outer Perimeter
    ax.add_patch(patches.Rectangle((tv_cx - w_out/2, tv_cy - h_out/2), w_out, h_out,
                                   facecolor='#CFD8DC', edgecolor='#37474F', linewidth=2.0))
    # Inner Cavity
    ax.add_patch(patches.Rectangle((tv_cx - w_in/2, tv_cy - h_in/2), w_in, h_in,
                                   facecolor='#ECEFF1', edgecolor='#78909C', linestyle='--', linewidth=1.5))
    
    # PCB Outline Option A (48 x 28 mm -> w=35.2, h=20.5)
    w_pcb, h_pcb = 35.2, 20.5
    c_s = 1.5
    pcb_pts = [
        (tv_cx - w_pcb/2 + c_s, tv_cy - h_pcb/2),
        (tv_cx + w_pcb/2 - c_s, tv_cy - h_pcb/2),
        (tv_cx + w_pcb/2, tv_cy - h_pcb/2 + c_s),
        (tv_cx + w_pcb/2, tv_cy + h_pcb/2 - c_s),
        (tv_cx + w_pcb/2 - c_s, tv_cy + h_pcb/2),
        (tv_cx - w_pcb/2 + c_s, tv_cy + h_pcb/2),
        (tv_cx - w_pcb/2, tv_cy + h_pcb/2 - c_s),
        (tv_cx - w_pcb/2, tv_cy - h_pcb/2 + c_s)
    ]
    ax.add_patch(patches.Polygon(pcb_pts, closed=True, facecolor='#A5D6A7', edgecolor='#2E7D32', linewidth=1.5, alpha=0.85))
    ax.text(tv_cx, tv_cy, "PCB FR4 (48 x 28 mm)\nCut-to-Fit Kotak X5", color='#1B5E20', fontsize=8, fontweight='bold', ha='center', va='center')
    
    # 4x Screw Boss Standoffs
    for sx, sy in [(-18.3, -9.5), (18.3, -9.5), (18.3, 9.5), (-18.3, 9.5)]:
        ax.add_patch(patches.Circle((tv_cx + sx, tv_cy + sy), radius=1.8, facecolor='#B0BEC5', edgecolor='#455A64', linewidth=1.0))
        ax.add_patch(patches.Circle((tv_cx + sx, tv_cy + sy), radius=0.8, facecolor='#263238', edgecolor='none'))
        
    # Top Lid LED Peek Hole (Ø3.2mm)
    ax.add_patch(patches.Circle((tv_cx - 7.5, tv_cy + 2.5), radius=1.5, facecolor='#E91E63', edgecolor='#880E4F', linewidth=1.5))
    ax.annotate("Lubang Intip LED 1\nØ 3.2 mm (Tutup Atas)", xy=(tv_cx - 7.5, tv_cy + 2.5), xytext=(tv_cx - 16, tv_cy + 16),
                arrowprops=dict(arrowstyle="->", color='#880E4F', lw=1.2), fontsize=7.5, color='#880E4F', fontweight='bold')
    
    # Dual-Access Opening Callouts (Front/Side Cutout indicators)
    ax.annotate("Bukaan Kabel DC Masuk\nØ 5.5 mm (KF301-2P)", xy=(tv_cx - w_out/2, tv_cy), xytext=(tv_cx - w_out/2 - 16, tv_cy - 10),
                arrowprops=dict(arrowstyle="->", color='#E65100', lw=1.2), fontsize=7.5, color='#E65100', fontweight='bold')
    
    ax.annotate("Slot Akses USB-C\n10 x 4 mm (ESP32-C3)", xy=(tv_cx + w_out/2, tv_cy), xytext=(tv_cx + w_out/2 + 2, tv_cy - 10),
                arrowprops=dict(arrowstyle="->", color='#00695C', lw=1.2), fontsize=7.5, color='#00695C', fontweight='bold')
    
    # Dimensions on Top View
    ax.text(tv_cx, tv_cy + h_out/2 + 2.5, "60.00 mm (Panjang Luar)", color='#263238', fontsize=8, fontweight='bold', ha='center')
    ax.text(tv_cx - w_out/2 - 2.5, tv_cy, "36.00 mm\n(Lebar Luar)", color='#263238', fontsize=8, fontweight='bold', ha='center', va='center', rotation=90)
    ax.text(tv_cx, tv_cy - h_out/2 - 3.5, "PANDANGAN ATAS (TOP VIEW) — SKALA 1:1", color='#37474F', fontsize=8.5, fontweight='bold', ha='center')

    # -------------------------------------------------------------------------
    # 2. FRONT VIEW & DRILL TEMPLATE (PANDANGAN DEPAN) - (X: 5 to 50, Y: 12 to 45)
    # -------------------------------------------------------------------------
    fv_cx, fv_cy = 28, 28
    fv_h = 18.3 # 25 mm height scaled
    
    # Enclosure Body Front View
    ax.add_patch(patches.Rectangle((fv_cx - w_out/2, fv_cy - fv_h/2), w_out, fv_h,
                                   facecolor='#CFD8DC', edgecolor='#37474F', linewidth=2.0))
    # Parting Line (Lid joint 5mm from top)
    lid_h = fv_h * (5.0 / 25.0)
    ax.plot([fv_cx - w_out/2, fv_cx + w_out/2], [fv_cy + fv_h/2 - lid_h, fv_cy + fv_h/2 - lid_h],
            color='#546E7A', linestyle='--', linewidth=1.5)
    ax.text(fv_cx, fv_cy + fv_h/2 - lid_h/2, "Tutup Kotak (Lid 5.0 mm)", color='#37474F', fontsize=7, ha='center', va='center')
    ax.text(fv_cx, fv_cy - fv_h/4, "Kotak Dasar (Base Tub 20.0 mm)", color='#37474F', fontsize=7, ha='center', va='center')
    
    # Left Wall DC Hole Indicator (Ø5.5 mm)
    ax.add_patch(patches.Circle((fv_cx - w_out/2 + 4.5, fv_cy - 2.5), radius=2.0, facecolor='#FFCC80', edgecolor='#E65100', linewidth=1.5))
    ax.text(fv_cx - w_out/2 + 4.5, fv_cy - 7.0, "Lubang Bor\nØ 5.5 mm", color='#E65100', fontsize=6.5, fontweight='bold', ha='center')
    
    # Right Wall USB-C Slot Indicator (10 x 4 mm)
    ax.add_patch(patches.Rectangle((fv_cx + w_out/2 - 8.5, fv_cy - 3.5), 7.5, 3.0,
                                   facecolor='#B2DFDB', edgecolor='#00695C', linewidth=1.5))
    ax.text(fv_cx + w_out/2 - 4.8, fv_cy - 7.0, "Slot USB-C\n10 x 4 mm", color='#00695C', fontsize=6.5, fontweight='bold', ha='center')
    
    ax.text(fv_cx + w_out/2 + 2.5, fv_cy, "25.00 mm\n(Tinggi Luar)", color='#263238', fontsize=8, fontweight='bold', ha='left', va='center')
    ax.text(fv_cx, fv_cy - fv_h/2 - 3.5, "PANDANGAN DEPAN (FRONT VIEW) — POLA PENGEBORAN KOTAK", color='#37474F', fontsize=8.5, fontweight='bold', ha='center')

    # -------------------------------------------------------------------------
    # 3. SIDE VIEW & Z-AXIS STACKUP CLEARANCE (PANDANGAN SAMPING / POTONGAN)
    # Right Column (X: 52 to 95, Y: 18 to 90)
    # -------------------------------------------------------------------------
    sv_x0, sv_y0 = 55, 32
    sv_w, sv_h = 38, 55 # Scaled representation of Z axis stackup
    
    ax.add_patch(patches.Rectangle((sv_x0, sv_y0), sv_w, sv_h, facecolor='#FAFAFA', edgecolor='#37474F', linewidth=1.8))
    ax.text(sv_x0 + sv_w/2, sv_y0 + sv_h + 2.5, "DIAGRAM TUMPUKAN VERTIKAL (Z-AXIS STACKUP CLEARANCE)",
            color='#1A237E', fontsize=9.5, fontweight='bold', ha='center')
    
    # Internal Usable Height (20.0 mm ceiling)
    # Let 1 mm height = 2.5 canvas units. Total 20mm = 50 canvas units.
    floor_y = sv_y0 + 2.5
    ceil_y = floor_y + 20.0 * 2.5 # = floor_y + 50
    
    # Base floor and ceiling lines
    ax.plot([sv_x0 + 2, sv_x0 + sv_w - 2], [floor_y, floor_y], color='#37474F', linewidth=2.5)
    ax.text(sv_x0 + 3, floor_y - 1.8, "Z = 0.0 mm (Lantai Dasar Casing ABS)", fontsize=7, color='#37474F', fontweight='bold')
    
    ax.plot([sv_x0 + 2, sv_x0 + sv_w - 2], [ceil_y, ceil_y], color='#D32F2F', linestyle='--', linewidth=2.0)
    ax.text(sv_x0 + 3, ceil_y + 1.2, "Z = 20.0 mm (Batas Maksimum Plafon Internal Tutup X5)", fontsize=7, color='#D32F2F', fontweight='bold')
    
    # Layer 1: PCB FR4 (1.6 mm)
    pcb_top = floor_y + 1.6 * 2.5
    ax.add_patch(patches.Rectangle((sv_x0 + 5, floor_y), sv_w - 10, 1.6 * 2.5, facecolor='#A5D6A7', edgecolor='#2E7D32', linewidth=1.0))
    ax.text(sv_x0 + sv_w/2, (floor_y + pcb_top)/2, "FR4 Perfboard (Tebal: 1.6 mm)", color='#1B5E20', fontsize=7, fontweight='bold', ha='center', va='center')
    
    # Layer 2: Female Header Socket (8.5 mm)
    hdr_top = pcb_top + 8.5 * 2.5
    ax.add_patch(patches.Rectangle((sv_x0 + 8, pcb_top), 8, 8.5 * 2.5, facecolor='#424242', edgecolor='#212121', linewidth=1.0))
    ax.add_patch(patches.Rectangle((sv_x0 + sv_w - 16, pcb_top), 8, 8.5 * 2.5, facecolor='#424242', edgecolor='#212121', linewidth=1.0))
    ax.text(sv_x0 + sv_w/2, (pcb_top + hdr_top)/2 - 4.0, "Socket Female Header 2x (1x8)\n(Tinggi Pin: 8.5 mm)", color='#424242', fontsize=7, ha='center')
    
    # Layer 3: ESP32-C3 SuperMini PCB + Components (3.6 mm)
    esp_top = hdr_top + 3.6 * 2.5
    ax.add_patch(patches.Rectangle((sv_x0 + 6, hdr_top), sv_w - 12, 3.6 * 2.5, facecolor='#3F51B5', edgecolor='#1A237E', linewidth=1.2))
    ax.text(sv_x0 + sv_w/2, (hdr_top + esp_top)/2, "Modul ESP32-C3 SuperMini (Tebal: 3.6 mm)", color='white', fontsize=7, fontweight='bold', ha='center', va='center')
    
    # Clearance Margin Indicator (+6.3 mm)
    ax.add_patch(patches.Rectangle((sv_x0 + 6, esp_top), sv_w - 12, ceil_y - esp_top, facecolor='#E8F5E9', edgecolor='#4CAF50', hatch='..', alpha=0.7))
    ax.text(sv_x0 + sv_w/2, (esp_top + ceil_y)/2, "RUANG BEBAS AMAN: +6.3 mm\n(Clearance Vertikal Bebas Tekanan)", 
            color='#2E7D32', fontsize=8, fontweight='bold', ha='center', va='center')
    
    # Side Dimension Callout: Total Height = 13.7 mm
    ax.annotate("", xy=(sv_x0 + sv_w - 3, floor_y), xytext=(sv_x0 + sv_w - 3, esp_top),
                arrowprops=dict(arrowstyle="<->", color='#004D40', lw=1.5))
    ax.text(sv_x0 + sv_w - 1.5, (floor_y + esp_top)/2, "Total Stackup:\n13.7 mm", color='#004D40', fontsize=7.5, fontweight='bold', va='center')
    
    # Component comparison callout (C1 Elco & KF301-2P)
    ax.text(sv_x0 + 4, sv_y0 + 5.0, "Komponen Lain:\n• Elco C1 100µF: Tinggi 11.0mm (Total: 12.6mm -> Margin +7.4mm)\n• Terminal KF301-2P: Tinggi 10.0mm (Total: 11.6mm -> Margin +8.4mm)",
            fontsize=7, color='#37474F', bbox=dict(boxstyle="round,pad=0.4", facecolor='#FFF9C4', edgecolor='#FBC02D', lw=1.0))
    
    # -------------------------------------------------------------------------
    # 4. TITLE BLOCK (BOTTOM FULL WIDTH)
    # -------------------------------------------------------------------------
    tb_x, tb_y, tb_w, tb_h = 3, 2, 94, 9.5
    ax.add_patch(patches.Rectangle((tb_x, tb_y), tb_w, tb_h, facecolor='#ECEFF1', edgecolor='#37474F', linewidth=1.5))
    ax.text(tb_x + 2.0, tb_y + 7.0, "PROYEK: BLACKOUT CONTINGENCY ORCHESTRATOR (BCO) — MEKANIKAL & ENCLOSURE", 
            fontsize=9.5, fontweight='bold', color='#263238')
    ax.text(tb_x + 2.0, tb_y + 4.8, "LEMBAR 4: MECHANICAL ENCLOSURE CAD & DRILLING BLUEPRINT (KOTAK ABS X5: 60 x 36 x 25 mm)", 
            fontsize=8.5, color='#37474F')
    ax.text(tb_x + 2.0, tb_y + 2.6, "DOC NO: BCO-DWG-MEC-004 | REV: 1.1 | TANGGAL: 2026-10-31 | SHEET 4 OF 4 | SATUAN: MILIMETER (mm)", 
            fontsize=8, color='#455A64')
    ax.text(tb_x + 2.0, tb_y + 0.8, "AUTHOR: Ahmad Rifa'i Wibisono (UHAMKA / PRISM HUB) | DUAL-ACCESS TERMINAL & USB-C", 
            fontsize=7.5, color='#607D8B')

    plt.tight_layout()
    fig.savefig(str(svg_path), format='svg', bbox_inches='tight')
    plt.close(fig)
    print(f"  [OK] Saved SVG : {svg_path} ({svg_path.stat().st_size} bytes)")

def generate_markdown_spec(md_path):
    print("  - Generating Mechanical CAD Specification Markdown Document...")
    content = r"""# Spesifikasi Teknis CAD Mekanikal & Pola Pengeboran Casing BCO Sentry Node v1.0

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
"""
    md_path.write_text(content, encoding='utf-8')
    print(f"  [OK] Saved MD  : {md_path} ({md_path.stat().st_size} bytes)")

def main():
    print("[4/4] Generating BCO Enclosure CAD Blueprint & Spec (Sheet 4)...")
    dxf_path = ENCLOSURE_DIR / "BCO_ENCLOSURE_CAD_v1.0.dxf"
    svg_path = ENCLOSURE_DIR / "BCO_ENCLOSURE_CAD_v1.0.svg"
    md_path = ENCLOSURE_DIR / "BCO_ENCLOSURE_CAD_v1.0.md"
    
    generate_dxf(dxf_path)
    generate_svg(svg_path)
    generate_markdown_spec(md_path)

if __name__ == "__main__":
    main()
