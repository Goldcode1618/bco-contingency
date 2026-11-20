"""
generate_hardware_diagrams.py
========================================================================================
Blackout Contingency Orchestrator (BCO) — Hardware Diagram & Layout Generator (v1.1)
Workstation : AM5 (GOLDENRATIO1618)
Target MCU  : ESP32-C3 SuperMini Node
Output      : 
  - hardware/bco_sentry_schemdraw_schematic.svg & hardware/bco_sentry_schematic.svg
  - hardware/bco_sentry_schematic.png (300 DPI Schemdraw Precision Schematic)
  - hardware/bco_sentry_perfboard_layout.svg
  - hardware/bco_sentry_perfboard_layout.png (300 DPI FR4 Centered Perfboard Assembly Guide)
========================================================================================
"""

import os
import sys
import math
import shutil
from pathlib import Path

# Ensure headless matplotlib backend
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patches as patches

import schemdraw
import schemdraw.elements as elm

HARDWARE_DIR = Path(r"C:\Antigravity\BCO-CONTINGENCY\hardware")
HARDWARE_DIR.mkdir(parents=True, exist_ok=True)


# ======================================================================================
# HELPER FUNCTIONS: HIGH-CONTRAST BADGES, COORDINATES & SOLDER PUDDLES
# ======================================================================================
def add_badge_text(ax, x, y, text, color='#FFFFFF', bg_color='#111827', edge_color='#4B5563',
                   fontsize=8.0, weight='bold', ha='center', va='center', alpha=0.90, zorder=15):
    bbox = dict(boxstyle='round,pad=0.25', facecolor=bg_color, edgecolor=edge_color, alpha=alpha, linewidth=0.8)
    return ax.text(x, y, text, color=color, fontsize=fontsize, weight=weight,
                   ha=ha, va=va, bbox=bbox, zorder=zorder)


def add_coord_badge(ax, x, y, text, color='#E0F2FE', fontsize=7.5, weight='bold',
                    ha='center', va='center', zorder=15):
    bbox = dict(boxstyle='round,pad=0.18', facecolor='#0F172A', edgecolor='#334155', alpha=0.92, linewidth=0.6)
    return ax.text(x, y, text, color=color, fontsize=fontsize, weight=weight,
                   ha=ha, va=va, bbox=bbox, zorder=zorder)


def add_solder_puddle(ax, x, y, color):
    """Draws a solid high-density tinned solder puddle with realistic specular highlight."""
    puddle = plt.Circle((x, y), 0.44, color=color, ec='#E2E8F0', lw=0.8, alpha=0.95, zorder=10)
    ax.add_patch(puddle)
    highlight = plt.Circle((x - 0.08, y + 0.08), 0.12, color='#FFFFFF', alpha=0.55, zorder=11)
    ax.add_patch(highlight)


# ======================================================================================
# 1. ELECTRICAL CALCULATIONS & ASSERTIONS (PRE-DIODE SENSE REVISED)
# ======================================================================================
def verify_electrical_parameters():
    print("[1/3] Verifying Electrical Parameters & ADC Safety Margins (v1.1)...")
    v_in = 5.00          # Nominal USB / Wall adapter input voltage (Volts)
    v_d1_drop = 0.35     # 1N5819 Schottky forward voltage drop at low current (~30-50mA)
    v_rail_5v = v_in - v_d1_drop # Post-diode protected 5V rail (~4.65V)
    
    r1 = 10000.0         # 10 kΩ 1% metal film (Upper divider leg - Lengan Atas)
    r2 = 18000.0         # 18 kΩ 1% metal film (Lower divider leg - Lengan Bawah)
    c3 = 100e-9          # 100 nF MLCC ceramic capacitor
    
    # REVISED FORMULA: R1 takes raw power BEFORE D1 (Pre-diode Vin = 5.00V)
    # This guarantees instantaneous voltage collapse when AC grid fails without C1 hold-up.
    div_ratio = r2 / (r1 + r2) # 18 / 28 = 0.642857
    v_adc = v_in * div_ratio   # 5.00 * (18 / 28) = 3.214 V
    
    # Equivalent Thevenin resistance & Cutoff frequency
    r_th = (r1 * r2) / (r1 + r2) # 6428.57 Ω
    f_cutoff = 1.0 / (2.0 * math.pi * r_th * c3) # ~247.5 Hz
    
    # Power indicator LED current (Green LED Vf ≈ 2.1V, fed from post-D1 protected rail)
    r_led = 1000.0
    v_led_f = 2.10
    i_led = (v_rail_5v - v_led_f) / r_led # ~2.55 mA
    
    # Clamping diode D2 (1N4148): clamps any transient exceeding 3.3V + Vf (~3.9V) to MCU 3.3V rail
    v_clamp_max = 3.30 + 0.60
    
    print(f"  - V_in Pre-Diode Raw  : {v_in:.2f} V")
    print(f"  - V_rail (+5V Post-D1): {v_rail_5v:.2f} V (Protected by 1N5819 Schottky)")
    print(f"  - Divider Ratio       : {div_ratio:.4f} (R1=10k, R2=18k)")
    print(f"  - V_ADC at GPIO 2     : {v_adc:.3f} V (Nominal Pre-Diode Tap: 5.00 * 18/28 = 3.214 V)")
    print(f"  - Headroom to 3.3V    : {3.30 - v_adc:.3f} V (Within ESP32-C3 3.3V I/O domain)")
    print(f"  - D2 Clamping Ceiling : {v_clamp_max:.2f} V (Fast transient protection to 3V3 rail)")
    print(f"  - Thevenin Resistance : {r_th:.1f} Ω")
    print(f"  - RC Cutoff Frequency : {f_cutoff:.1f} Hz (Effective for 50Hz/100Hz ripple & RF noise suppression)")
    print(f"  - LED1 Current        : {i_led * 1000.0:.2f} mA (Optimal for 3mm high-efficiency green LED)")
    
    # Safety Assertions
    assert 3.10 <= v_adc <= 3.25, f"V_ADC {v_adc:.3f}V exceeds safety target range [3.10V, 3.25V]!"
    assert 200.0 <= f_cutoff <= 300.0, f"Cutoff frequency {f_cutoff:.1f}Hz out of target [200Hz, 300Hz]!"
    assert 2.0 <= (i_led * 1000.0) <= 4.0, f"LED current {i_led*1000:.2f}mA out of bounds!"
    print("  [PASS] All electrical parameters verified successfully.\n")


# ======================================================================================
# 2. SCHEMATIC GENERATION (SCHEMDRAW IEEE / IEC FORMAT - PILAR 5)
# ======================================================================================
def generate_circuit_schematic():
    print("[2/3] Generating IEEE Precision Schematic via Schemdraw...")
    schematic_svg = HARDWARE_DIR / "bco_sentry_schematic.svg"
    schematic_schemdraw_svg = HARDWARE_DIR / "bco_sentry_schemdraw_schematic.svg"
    schematic_schemdraw_png = HARDWARE_DIR / "bco_sentry_schemdraw_schematic.png"

    with schemdraw.Drawing(show=False) as d:
        d.config(fontsize=10.0, font='sans-serif', unit=2.8, lw=1.6)

        # ------------------------------------------------------------------------------
        # 1. MAIN +5V POWER PATH & DECOUPLING (ELEVATION Y = 0.0)
        # ------------------------------------------------------------------------------
        # J1 Pin 1 (Vin +5V Adaptor)
        j1_top = d.add(elm.Dot().at((0, 0)).label('J1:1 (Vin +5V Adaptor)', loc='left', color='#D32F2F'))
        d.add(elm.Line().right().at((0, 0)).to((2.5, 0)).color('#D32F2F').linewidth(2.0))
        
        # PRE-DIODE SENSE TAP (Before D1 Anode)
        vin_pre_d1 = d.add(elm.Dot().at((2.5, 0)).color('#D32F2F'))
        d.add(elm.Label().label('Pre-D1 Vin Tap (5.00V)', loc='bottom', color='#D32F2F').at((2.2, -0.4)))

        # Reverse Polarity Protection Schottky Diode D1 (1N5819)
        d.add(elm.Line().right().at((2.5, 0)).to((3.5, 0)).color('#D32F2F'))
        d.add(elm.Diode().right().at((3.5, 0)).length(2.2).label('D1 (1N5819)\nSchottky', loc='top', color='#1E293B'))
        
        # +5V Protected Rail
        p_5v_node = d.add(elm.Dot().at((5.7, 0)).color('#C62828'))
        d.add(elm.Label().label('+5V Protected Rail (4.65V)', loc='top', color='#C62828').at((7.5, 0.35)))
        d.add(elm.Line().right().at((5.7, 0)).to((15.0, 0)).color('#C62828').linewidth(2.0))

        # Decoupling C1 (100uF Elco) at X = 7.0
        d.add(elm.Dot().at((7.0, 0)).color('#C62828'))
        d.add(elm.Line().down().at((7.0, 0)).to((7.0, -1.0)).color('#C62828'))
        d.add(elm.Capacitor(polar=True).down().at((7.0, -1.0)).length(2.0).label('C1 (100µF 16V)\nElco Radial', loc='left', color='#1E3A8A'))
        d.add(elm.Line().down().to((7.0, -4.0)).color('#1565C0'))
        d.add(elm.Dot().at((7.0, -4.0)).color('#1565C0'))

        # Decoupling C2 (100nF MLCC) at X = 9.5
        d.add(elm.Dot().at((9.5, 0)).color('#C62828'))
        d.add(elm.Line().down().at((9.5, 0)).to((9.5, -1.0)).color('#C62828'))
        d.add(elm.Capacitor().down().at((9.5, -1.0)).length(2.0).label('C2 (100nF 50V)\nMLCC Bypass', loc='left', color='#D97706'))
        d.add(elm.Line().down().to((9.5, -4.0)).color('#1565C0'))
        d.add(elm.Dot().at((9.5, -4.0)).color('#1565C0'))

        # Power LED Indicator (R_LED 1k + LED1 Green) at X = 12.0
        d.add(elm.Dot().at((12.0, 0)).color('#C62828'))
        d.add(elm.Line().down().at((12.0, 0)).to((12.0, -0.8)).color('#C62828'))
        d.add(elm.Resistor().down().at((12.0, -0.8)).length(1.4).label('R_LED (1kΩ)', loc='left', color='#78350F'))
        d.add(elm.LED().down().length(1.4).label('LED1 (Green 3mm)', loc='left', color='#15803D'))
        d.add(elm.Line().down().to((12.0, -4.0)).color('#1565C0'))
        d.add(elm.Dot().at((12.0, -4.0)).color('#1565C0'))

        # +5V Protected to MCU Pin 1
        d.add(elm.Dot().at((15.0, 0)).label('To ESP32-C3 Pin 1\n(5V Vin / VBUS)', loc='right', color='#C62828'))

        # Ground Bus Rail (Bottom at Y = -4.0)
        d.add(elm.Dot().at((0, -4.0)).label('J1:2 (GND Common)', loc='left', color='#1565C0'))
        d.add(elm.Line().right().at((0, -4.0)).to((15.0, -4.0)).color('#1565C0').linewidth(2.2))
        d.add(elm.Ground().at((0, -4.0)))
        d.add(elm.Label().label('Common Star Ground Bus (0.00V)', loc='bottom', color='#1565C0').at((7.5, -4.3)))
        d.add(elm.Dot().at((15.0, -4.0)).label('To ESP32-C3 Pin 2\n(GND Star Return)', loc='right', color='#1565C0'))

        # ------------------------------------------------------------------------------
        # 2. GRID SENSING DIVIDER (ELEVATION Y = 3.6 TO Y = 6.2)
        # ------------------------------------------------------------------------------
        # Rise UP from Pre-D1 tap at (2.5, 0) to Y = 6.2
        d.add(elm.Line().up().at((2.5, 0)).to((2.5, 6.2)).color('#E65100').linewidth(2.0))
        d.add(elm.Line().right().at((2.5, 6.2)).to((6.0, 6.2)).color('#E65100').linewidth(2.0))
        r1_in = d.add(elm.Dot().at((6.0, 6.2)).color('#E65100'))
        d.add(elm.Label().label('Sense Input Tap (Pre-D1 = 5.00V)', loc='top', color='#E65100').at(r1_in.end))

        # Upper Divider Leg R1 (10k 1% Metal Film)
        d.add(elm.Resistor().down().at((6.0, 6.2)).length(2.4).label('R1 (10kΩ 1%)\n[Pre-D1 / Upper Leg]', loc='left', color='#0284C7'))
        d.add(elm.Dot().at((6.0, 3.8)).color('#2E7D32'))
        d.add(elm.Label().label('ADC_SENSE (V_nom = 3.214V)', loc='top', color='#2E7D32').at((7.5, 4.3)))

        # Horizontal ADC Sense Bus at Y = 3.8
        d.add(elm.Line().right().at((6.0, 3.8)).to((15.0, 3.8)).color('#2E7D32').linewidth(2.0))

        # Lower Divider Leg R2 (18k 1% Metal Film) down from Y = 3.8 to GND at Y = 1.6
        d.add(elm.Dot().at((8.5, 3.8)).color('#2E7D32'))
        d.add(elm.Resistor().down().at((8.5, 3.8)).length(2.2).color('#0284C7'))
        d.add(elm.Label().label('R2 (18kΩ 1%)\n[GND Arm]', loc='right', color='#0284C7').at((8.7, 2.7)))
        d.add(elm.Ground().at((8.5, 1.6)))

        # Low-Pass Filter Capacitor C3 (100nF MLCC) down from Y = 3.8 to GND at Y = 1.6
        d.add(elm.Dot().at((11.0, 3.8)).color('#2E7D32'))
        d.add(elm.Capacitor().down().at((11.0, 3.8)).length(2.2).label('C3 (100nF)\nLPF (fc=247.6Hz)', loc='right', color='#D97706'))
        d.add(elm.Ground().at((11.0, 1.6)))

        # Clamping Diode D2 (1N4148) pointing UP from ADC Sense (3.8) to 3V3 (6.2)
        d.add(elm.Dot().at((13.0, 3.8)).color('#2E7D32'))
        d.add(elm.Diode().up().at((13.0, 3.8)).length(2.4).label('D2 (1N4148)', loc='left', color='#EA580C'))
        v3v3_clamp = d.add(elm.Dot().at((13.0, 6.2)).color('#F57C00'))
        d.add(elm.Label().label('+3.3V Clamp\n(MCU Pin 3)', loc='top', color='#F57C00').at((13.0, 6.4)))

        # Connect ADC Sense to ESP32-C3 Pin 6 (GPIO 2 / ADC1_CH2)
        d.add(elm.Dot().at((15.0, 3.8)).label('To ESP32-C3 Pin 6\n(GPIO 2 / ADC1_CH2)\nV_sense = 5.00V * (18/28) = 3.214 V', loc='right', color='#2E7D32'))

        # Save Schemdraw outputs
        d.save(str(schematic_schemdraw_svg))
        d.save(str(schematic_schemdraw_png), dpi=300)

    print(f"  [SAVED] Schemdraw SVG   : {schematic_schemdraw_svg}")
    print(f"  [SAVED] Schemdraw Raster : {schematic_schemdraw_png}\n")


# ======================================================================================
# 3. PERFBOARD ASSEMBLY LAYOUT GENERATION (5 PILLARS MECHATRONICS OVERHAUL)
# ======================================================================================
def generate_perfboard_layout():
    print("[3/3] Generating Centered FR4 Perfboard Assembly Layout (Top & Bottom)...")
    layout_svg = HARDWARE_DIR / "bco_sentry_perfboard_layout.svg"
    layout_png = HARDWARE_DIR / "bco_sentry_perfboard_layout.png"

    # PILAR 1: FOKUS KANVAS & ZOOM AREA AKTIF
    # Ratio height: ax_top (-1.0 to 14.0 = 15.0), ax_bot (-4.2 to 14.0 = 18.2)
    fig, (ax_top, ax_bot) = plt.subplots(2, 1, figsize=(15, 17), dpi=300,
                                         gridspec_kw={'height_ratios': [15.0, 18.2]})
    fig.patch.set_facecolor('#0B1120') # Deep slate professional darkroom background

    # Setup axes limits strictly
    ax_top.set_xlim(-1.8, 21.8)
    ax_top.set_ylim(-1.0, 14.0)

    ax_bot.set_xlim(-1.8, 21.8)
    ax_bot.set_ylim(-4.2, 14.0)

    for ax, title, is_bottom in [(ax_top, "TOP VIEW: Component Placement & Assembly Architecture (v1.1)", False),
                                 (ax_bot, "BOTTOM VIEW: Solder Bridge Traces & Zero-Jumper Track Guide (v1.1)", True)]:
        ax.set_facecolor('#0B1120')
        ax.set_aspect('equal')
        ax.axis('off')

        # ------------------------------------------------------------------------------
        # 1. ABS X5 ENCLOSURE BOUNDARIES (OUTER & INNER)
        # ------------------------------------------------------------------------------
        # Outer Shell: 60mm / 2.54mm = 23.62 units, 36mm / 2.54mm = 14.17 units
        outer_box = patches.Rectangle((10.0 - 23.62/2, 6.0 - 14.17/2), 23.62, 14.17, 
                                      linewidth=1.8, edgecolor='#475569', facecolor='#1E293B', linestyle=':', zorder=1)
        ax.add_patch(outer_box)
        
        # Inner Cavity: 54mm / 2.54mm = 21.26 units, 30mm / 2.54mm = 11.81 units
        inner_cavity = patches.Rectangle((10.0 - 21.26/2, 6.0 - 11.81/2), 21.26, 11.81, 
                                         linewidth=1.5, edgecolor='#64748B', facecolor='#1E293B', zorder=2)
        ax.add_patch(inner_cavity)

        # ------------------------------------------------------------------------------
        # 2. RAW FR4 PERFBOARD SUBSTRATE (5x7 cm: 70mm x 50mm centered at X=10, Y=6)
        # ------------------------------------------------------------------------------
        # 70mm / 2.54 = 27.56 units, 50mm / 2.54 = 19.69 units
        fr4_board = patches.Rectangle((10.0 - 27.56/2, 6.0 - 19.69/2), 27.56, 19.69, 
                                      linewidth=2.5, edgecolor='#064E3B', facecolor='#065F46', zorder=3)
        ax.add_patch(fr4_board)

        # ------------------------------------------------------------------------------
        # 3. CUTTING GUIDE LINE (50.0 mm x 30.0 mm AMBER DASHED BOX - PILAR 2)
        # ------------------------------------------------------------------------------
        # 50mm / 2.54 = 19.685 units, 30mm / 2.54 = 11.811 units
        cut_guide = patches.Rectangle((10.0 - 19.685/2, 6.0 - 11.811/2), 19.685, 11.811, 
                                      linewidth=1.5, edgecolor='#F59E0B', facecolor='none', linestyle='--', zorder=6)
        ax.add_patch(cut_guide)
        add_badge_text(ax, 10.0, 12.85, "CUTTING GUIDE: 50.0 x 30.0 mm (Fit for ABS Box X5)", 
                       color='#FBBF24', bg_color='#451A03', edge_color='#F59E0B', fontsize=7.5, weight='bold', zorder=16)

        # Subplot Title (Above Cutting Guide)
        ax.text(10.0, 13.5, title, color='#F8FAFC', fontsize=11.5, ha='center', weight='bold')

        # ------------------------------------------------------------------------------
        # 4. ACTIVE CORE MATRIX PADS (X1..X19, Y1..Y11, 2.54mm Grid)
        # ------------------------------------------------------------------------------
        for x in range(1, 20):
            for y in range(1, 12):
                pad = plt.Circle((x, y), 0.40, color='#D97706', ec='#B45309', lw=0.7, zorder=7)
                hole = plt.Circle((x, y), 0.20, color='#042F2E', zorder=8)
                ax.add_patch(pad)
                ax.add_patch(hole)

        # ------------------------------------------------------------------------------
        # PILAR 2: PERBAIKAN KOORDINAT & ELIMINASI TABRAKAN FRAME
        # Horizontal X1..X19: Y = 12.2 (Top) & Y = -0.2 (Bottom)
        # Vertical Y1..Y11: X = -0.6 (Left) & X = 20.6 (Right)
        # ------------------------------------------------------------------------------
        for x in range(1, 20):
            add_coord_badge(ax, x, 12.2, f"X{x}", color='#E0F2FE', fontsize=7.5, weight='bold')
            add_coord_badge(ax, x, -0.2, f"X{x}", color='#E0F2FE', fontsize=7.5, weight='bold')

        for y in range(1, 12):
            add_coord_badge(ax, -0.6, y, f"Y{y}", color='#E0F2FE', fontsize=7.5, weight='bold')
            add_coord_badge(ax, 20.6, y, f"Y{y}", color='#E0F2FE', fontsize=7.5, weight='bold')

        # ------------------------------------------------------------------------------
        # 5. VIEW-SPECIFIC DRAWINGS
        # ------------------------------------------------------------------------------
        if not is_bottom:
            # ==========================================================================
            # PILAR 3: TOP VIEW - PERUTEAN ORTOGONAL MANHATTAN 90° & ZERO TEXT CUT-OFF
            # ==========================================================================

            # J1: KF301-2P Terminal Block at X=1.5..3.5, Y=5 & Y=7
            j1_body = patches.Rectangle((0.6, 3.8), 2.8, 4.4, linewidth=1.5,
                                        edgecolor='#1E40AF', facecolor='#2563EB', zorder=9)
            ax.add_patch(j1_body)
            ax.add_patch(plt.Circle((2, 5), 0.55, color='#94A3B8', ec='#1E293B', lw=1.0, zorder=10))
            ax.add_patch(plt.Circle((2, 7), 0.55, color='#94A3B8', ec='#1E293B', lw=1.0, zorder=10))
            
            # J1 Badges (Anti-collision reposisi spasial)
            add_badge_text(ax, 2.0, 8.5, "J1: KF301-2P (Vin 5V PLN)", color='#60A5FA', edge_color='#2563EB', fontsize=8.0)
            add_badge_text(ax, 1.3, 5.0, "Vin (+5V)", color='#EF4444', bg_color='#0F172A', edge_color='#DC2626', fontsize=6.8)
            add_badge_text(ax, 1.3, 7.0, "GND", color='#60A5FA', bg_color='#0F172A', edge_color='#2563EB', fontsize=6.8)

            # D1: 1N5819 Schottky Diode (X=3 to X=5, Y=5)
            ax.plot([3, 5], [5, 5], color='#CBD5E1', lw=2.5, zorder=9)
            d1_body = patches.Rectangle((3.5, 4.7), 1.0, 0.6, color='#0F172A', ec='#334155', lw=1.0, zorder=10)
            ax.add_patch(d1_body)
            ax.plot([4.3, 4.3], [4.7, 5.3], color='#E2E8F0', lw=2.0, zorder=11) # Cathode band
            add_badge_text(ax, 4.0, 5.7, "D1: 1N5819 (Schottky)", color='#FDE047', edge_color='#CA8A04', fontsize=7.5)

            # R1: 10k 1% Pre-D1 Sense Resistor
            # Top-side resistor spanning from (X3, Y4) to (X9, Y4)
            ax.plot([3, 9], [4, 4], color='#CBD5E1', lw=2.0, zorder=9)
            ax.plot([3, 9], [4, 4], 'o', color='#38BDF8', markersize=4, zorder=12)
            # R1 Resistor Body along row Y4
            r1_body = patches.Rectangle((5.2, 3.7), 1.6, 0.6, color='#0284C7', ec='#0369A1', lw=1.0, zorder=10)
            ax.add_patch(r1_body)
            # 10k 1% 4-band metal film markings: Brown, Black, Orange, Brown
            ax.plot([5.5, 5.5], [3.7, 4.3], color='#78350F', lw=1.5, zorder=11)
            ax.plot([5.8, 5.8], [3.7, 4.3], color='#000000', lw=1.5, zorder=11)
            ax.plot([6.1, 6.1], [3.7, 4.3], color='#EA580C', lw=1.5, zorder=11)
            ax.plot([6.5, 6.5], [3.7, 4.3], color='#78350F', lw=1.5, zorder=11)
            add_badge_text(ax, 6.0, 3.15, "R1: 10kΩ 1% (Pre-D1 Vin)\n[Body: (X3,Y4)->(X9,Y4) | Solder Bridge Sisi Bawah]", 
                           color='#38BDF8', edge_color='#0284C7', fontsize=6.8)

            # C1: 100uF 16V Electrolytic (X=6, Y=5 (+) to Y=7 (GND))
            ax.plot([6, 6], [5, 7], color='#CBD5E1', lw=2.0, zorder=9)
            c1_cyl = plt.Circle((6, 6), 0.85, color='#1E3A8A', ec='#3B82F6', lw=1.2, zorder=10)
            ax.add_patch(c1_cyl)
            ax.text(6.35, 5.15, "+", color='#EF4444', fontsize=9, weight='bold', zorder=16)
            add_badge_text(ax, 6.0, 7.2, "C1: 100µF (Elco)", color='#FFFFFF', bg_color='#1E3A8A', edge_color='#3B82F6', fontsize=7.0)

            # C2: 100nF Ceramic MLCC (X=7, Y=5 to Y=7)
            ax.plot([7, 7], [5, 7], color='#CBD5E1', lw=1.8, zorder=9)
            c2_body = patches.Rectangle((6.7, 5.6), 0.6, 0.8, color='#D97706', ec='#F59E0B', lw=1.0, zorder=10)
            ax.add_patch(c2_body)
            add_badge_text(ax, 7.6, 6.0, "C2: 100nF\n(MLCC)", color='#FCD34D', edge_color='#D97706', fontsize=7.0)

            # R_LED: 1k (X=8, Y=5 to Y=6) & LED1 (X=8, Y=6 to Y=7) - Series Circuit with Pad at (X8, Y6)
            ax.plot([8, 8], [5, 6], color='#CBD5E1', lw=1.8, zorder=9)
            r_led_body = patches.Rectangle((7.75, 5.2), 0.5, 0.6, color='#D97706', ec='#78350F', lw=0.8, zorder=10)
            ax.add_patch(r_led_body)
            add_badge_text(ax, 8.0, 4.8, "R_LED (1kΩ 1/4W)", color='#FCD34D', edge_color='#D97706', fontsize=7.0)

            # Intermediate solder pad at (X8, Y6) between R_LED and LED1
            ax.plot([8], [6], 'o', color='#CBD5E1', markersize=4, zorder=12)

            ax.plot([8, 8], [6, 7], color='#CBD5E1', lw=1.8, zorder=9)
            led_dome = plt.Circle((8, 6.4), 0.45, color='#22C55E', ec='#15803D', lw=1.2, zorder=11)
            ax.add_patch(led_dome)
            add_badge_text(ax, 8.0, 6.8, "LED1 (Green 3mm)", color='#4ADE80', bg_color='#064E3B', edge_color='#16A34A', fontsize=7.0)

            # R2 Sense: 18k 1% (X=10, Y=3 to Y=1)
            ax.plot([10, 10], [3, 1], color='#CBD5E1', lw=1.8, zorder=9)
            r2_body = patches.Rectangle((9.75, 1.6), 0.5, 0.8, color='#0284C7', ec='#0369A1', lw=1.0, zorder=10)
            ax.add_patch(r2_body)
            add_badge_text(ax, 9.5, 1.6, "R2: 18kΩ 1% (GND Arm)", color='#38BDF8', edge_color='#0284C7', fontsize=7.0, ha='right')

            # C3 Filter: 100nF (X=11, Y=3 to Y=2)
            ax.plot([11, 11], [3, 2], color='#CBD5E1', lw=1.8, zorder=9)
            c3_body = patches.Rectangle((10.75, 2.2), 0.5, 0.6, color='#D97706', ec='#F59E0B', lw=1.0, zorder=10)
            ax.add_patch(c3_body)
            add_badge_text(ax, 11.5, 1.8, "C3: 100nF (Filter)", color='#FCD34D', edge_color='#D97706', fontsize=7.0, ha='left')

            # D2 Clamping: 1N4148 Clamp Diode (Locked strictly at X=13, Y=3 to Y=4)
            # Anode at (X13, Y3) on ADC Sense bus, Cathode at (X13, Y4) directly at MCU Pin 3 (3V3)
            ax.plot([13, 13], [3, 4], color='#CBD5E1', lw=1.8, zorder=9)
            d2_body = patches.Rectangle((12.75, 3.12), 0.5, 0.44, color='#EA580C', ec='#9A3412', lw=0.8, zorder=10)
            ax.add_patch(d2_body)
            ax.plot([12.75, 13.25], [3.45, 3.45], color='#000000', lw=1.6, zorder=11) # Cathode band
            add_badge_text(ax, 13.0, 2.3, "D2: 1N4148 (3V3 Clamp)\n[Anode Y3 -> Cathode Y4 (Pin 3)]", 
                           color='#F59E0B', edge_color='#EA580C', fontsize=6.8, ha='center')

            # ESP32-C3 SuperMini Module DIP-16 Socket Headers (Y=4 and Y=10)
            hdr_a = patches.Rectangle((10.6, 3.6), 7.8, 0.8, color='#1E293B', ec='#64748B', lw=1.2, zorder=9)
            hdr_b = patches.Rectangle((10.6, 9.6), 7.8, 0.8, color='#1E293B', ec='#64748B', lw=1.2, zorder=9)
            ax.add_patch(hdr_a)
            ax.add_patch(hdr_b)

            # MCU Body representation over the sockets
            mcu_body = patches.Rectangle((11.0, 4.3), 7.2, 5.4, color='#312E81', ec='#6366F1', lw=1.5, zorder=10)
            ax.add_patch(mcu_body)
            add_badge_text(ax, 14.5, 7.0, "ESP32-C3 SuperMini\n(Socketed DIP-16 MCU)", color='#FFFFFF', 
                           bg_color='#312E81', edge_color='#6366F1', fontsize=8.0, weight='bold')

            # USB-C Connector Outline (Facing Right at X=17.2..18.4)
            usb_c = patches.Rectangle((17.2, 6.2), 1.2, 1.6, color='#94A3B8', ec='#475569', lw=1.0, zorder=11)
            ax.add_patch(usb_c)
            add_badge_text(ax, 17.8, 7.0, "USB-C", color='#CBD5E1', bg_color='#1E293B', edge_color='#475569', fontsize=6.2, weight='bold')

            # Pin Callouts on Header A (Y=4) with discrete high-contrast pin badges
            add_badge_text(ax, 11, 4.0, "5V", color='#EF4444', bg_color='#1E1E2E', edge_color='#DC2626', fontsize=7.0, zorder=16)
            add_badge_text(ax, 12, 4.0, "GND", color='#60A5FA', bg_color='#1E1E2E', edge_color='#2563EB', fontsize=6.5, zorder=16)
            add_badge_text(ax, 13, 4.0, "3V3", color='#FBBF24', bg_color='#1E1E2E', edge_color='#D97706', fontsize=6.5, zorder=16)
            add_badge_text(ax, 14, 4.0, "IO0", color='#94A3B8', bg_color='#1E1E2E', edge_color='#475569', fontsize=5.8, zorder=16)
            add_badge_text(ax, 15, 4.0, "IO1", color='#94A3B8', bg_color='#1E1E2E', edge_color='#475569', fontsize=5.8, zorder=16)
            add_badge_text(ax, 16, 4.0, "IO2", color='#34D399', bg_color='#1E1E2E', edge_color='#059669', fontsize=7.0, zorder=16)
            add_badge_text(ax, 17, 4.0, "IO3", color='#94A3B8', bg_color='#1E1E2E', edge_color='#475569', fontsize=5.8, zorder=16)
            add_badge_text(ax, 18, 4.0, "IO4", color='#94A3B8', bg_color='#1E1E2E', edge_color='#475569', fontsize=5.8, zorder=16)

            # Pin Callouts on Header B (Y=10)
            add_badge_text(ax, 11, 10.0, "TX", color='#94A3B8', bg_color='#1E1E2E', edge_color='#475569', fontsize=5.8, zorder=16)
            add_badge_text(ax, 12, 10.0, "RX", color='#94A3B8', bg_color='#1E1E2E', edge_color='#475569', fontsize=5.8, zorder=16)
            add_badge_text(ax, 13, 10.0, "I10", color='#94A3B8', bg_color='#1E1E2E', edge_color='#475569', fontsize=5.8, zorder=16)
            add_badge_text(ax, 14, 10.0, "IO9", color='#94A3B8', bg_color='#1E1E2E', edge_color='#475569', fontsize=5.8, zorder=16)
            add_badge_text(ax, 15, 10.0, "IO8", color='#94A3B8', bg_color='#1E1E2E', edge_color='#475569', fontsize=5.8, zorder=16)
            add_badge_text(ax, 16, 10.0, "IO7", color='#94A3B8', bg_color='#1E1E2E', edge_color='#475569', fontsize=5.8, zorder=16)
            add_badge_text(ax, 17, 10.0, "IO6", color='#94A3B8', bg_color='#1E1E2E', edge_color='#475569', fontsize=5.8, zorder=16)
            add_badge_text(ax, 18, 10.0, "IO5", color='#94A3B8', bg_color='#1E1E2E', edge_color='#475569', fontsize=5.8, zorder=16)

        else:
            # ==========================================================================
            # PILAR 4: BOTTOM VIEW - JALUR SOLDER TEBAL & REALISTIS SOLDER PUDDLES
            # ==========================================================================

            # TRACE 1A: Pre-D1 Vin Tap (RED / AMBER)
            # From J1 Pin 1 (X=2, Y=5) -> D1 Anode (X=3, Y=5) -> R1 Top Leg (X=3, Y=4)
            ax.plot([2, 3], [5, 5], color='#EF4444', lw=5.5, solid_capstyle='round', zorder=9)
            ax.plot([3, 3], [5, 4], color='#F59E0B', lw=5.5, solid_capstyle='round', zorder=9)
            for px, py in [(2, 5), (3, 5), (3, 4)]:
                add_solder_puddle(ax, px, py, '#EF4444' if py == 5 else '#F59E0B')
            add_badge_text(ax, 2.2, 3.4, "TRACE 1A: PRE-D1 TAP\n(J1:1 / D1A -> R1+ [X3, Y4])", 
                           color='#FDE047', bg_color='#0F172A', edge_color='#D97706', fontsize=6.8)

            # TRACE 1B: +5V Protected Power Rail (RED)
            # D1 Cathode (X=5, Y=5) -> C1(+) (X=6, Y=5) -> C2 (X=7, Y=5) -> R_LED (X=8, Y=5)
            # Then from (X8, Y5) across empty pads (X9..X11, Y5) -> (X11, Y4) [ESP32 Pin 1 5V]
            ax.plot([5, 11, 11], [5, 5, 4], color='#EF4444', lw=5.5, solid_capstyle='round', zorder=9)
            for px, py in [(5, 5), (6, 5), (7, 5), (8, 5), (9, 5), (10, 5), (11, 5), (11, 4)]:
                add_solder_puddle(ax, px, py, '#EF4444')
            add_badge_text(ax, 6.5, 4.3, "TRACE 1B: +5V PROTECTED POWER BUS", 
                           color='#F87171', bg_color='#1E1E2E', edge_color='#DC2626', fontsize=7.5)

            # Intermediate Solder Puddle for R_LED to LED1 series junction at (X8, Y6)
            add_solder_puddle(ax, 8, 6, '#94A3B8')
            add_badge_text(ax, 8.8, 6.0, "PAD (X8, Y6):\nR_LED - LED1 JUNCTION", 
                           color='#CBD5E1', bg_color='#0F172A', edge_color='#475569', fontsize=6.0, ha='left')

            # TRACE 2: Ground Bus (BLUE) — 100% COLLISION-FREE STAR GROUND TOPOLOGY
            # 2A. Upper GND rail: J1:2 (X=2, Y=7) -> C1(-) (X=6, Y=7) -> C2 (X=7, Y=7) -> LED1(-) (X=8, Y=7)
            #     then continuing to ESP32 Pin 2 GND at (X=12, Y=4)
            ax.plot([2, 12, 12], [7, 7, 4], color='#3B82F6', lw=5.5, solid_capstyle='round', zorder=9)
            for px, py in [(2, 7), (6, 7), (7, 7), (8, 7), (9, 7), (10, 7), (11, 7), (12, 7), (12, 6), (12, 5), (12, 4)]:
                add_solder_puddle(ax, px, py, '#3B82F6')
            add_badge_text(ax, 5.0, 7.8, "TRACE 2A: MAIN STAR COMMON GND BUS", 
                           color='#60A5FA', bg_color='#0F172A', edge_color='#2563EB', fontsize=7.5)
            add_badge_text(ax, 12.0, 5.0, "PAD X12: PURE GND (0.00Ω)\n[NO BRIDGE TO X13]", 
                           color='#93C5FD', bg_color='#0F172A', edge_color='#3B82F6', fontsize=6.5)

            # 2B. Lower GND return: Safely routed via outer column X1 down to row Y1
            #     From J1:2 (X2, Y7) -> (X1, Y7) -> (X1, Y1) -> (X10, Y1) [R2-] -> (X11, Y1) -> (X11, Y2) [C3-]
            #     CRITICAL REPAIR: Completely eliminates the old bug where GND cut down column X10 and shorted ADC Sense at (10, 3)!
            ax.plot([2, 1, 1, 11, 11], [7, 7, 1, 1, 2], color='#3B82F6', lw=5.5, solid_capstyle='round', zorder=9)
            for px, py in [(1, 7), (1, 6), (1, 5), (1, 4), (1, 3), (1, 2), (1, 1),
                           (2, 1), (3, 1), (4, 1), (5, 1), (6, 1), (7, 1), (8, 1), (9, 1), (10, 1),
                           (11, 1), (11, 2)]:
                add_solder_puddle(ax, px, py, '#3B82F6')
            add_badge_text(ax, 5.5, 0.4, "TRACE 2B: SENSE GND RETURN (VIA X1 OUTER BUS — ZERO CROSSING)", 
                           color='#93C5FD', bg_color='#0F172A', edge_color='#3B82F6', fontsize=6.5)

            # TRACE 3: ADC Sense Node (GREEN)
            # Orthogonal routing for R1: From R1 bottom leg (X=9, Y=4) vertical drop 90° to (X=9, Y=3)
            ax.plot([9, 9], [4, 3], color='#10B981', lw=5.5, solid_capstyle='round', zorder=9)
            # Bus on Y3: R1 (X=9, Y=3) -> R2 (X=10, Y=3) -> C3 (X=11, Y=3) -> D2 Anode (X=13, Y=3) -> (X=16, Y=3) -> Pin 6 (X=16, Y=4)
            ax.plot([9, 13], [3, 3], color='#10B981', lw=5.5, solid_capstyle='round', zorder=9)
            ax.plot([13, 16, 16], [3, 3, 4], color='#10B981', lw=5.5, solid_capstyle='round', zorder=9)
            for px, py in [(9, 4), (9, 3), (10, 3), (11, 3), (12, 3), (13, 3), (14, 3), (15, 3), (16, 3), (16, 4)]:
                add_solder_puddle(ax, px, py, '#10B981')
            
            # D2 Locked strictly at (X13, Y3 to Y4):
            # Anode at (X13, Y3) [covered in Trace 3 puddles]
            # Cathode at (X13, Y4) [MCU Pin 3 3V3 clamp]
            add_solder_puddle(ax, 13, 4, '#F59E0B') # D2 Cathode to Pin 3 (3V3)
            add_badge_text(ax, 13.0, 4.6, "PAD (X13, Y4):\nD2 CATHODE + PIN 3 (3V3)", 
                           color='#FDE047', bg_color='#0F172A', edge_color='#D97706', fontsize=6.2)
            add_badge_text(ax, 13.5, 2.2, "TRACE 3: GPIO 2 ADC SENSE BUS (Y3)\n[R1 (X9,Y4->Y3) -> R2 -> C3 -> D2 (X13,Y3) -> IO2]", 
                           color='#34D399', bg_color='#064E3B', edge_color='#059669', fontsize=7.2)

            # TRACE 4: COMPLETELY ELIMINATED!
            # D2 Cathode is located directly on (X13, Y4) which aligns with Pin 3 3V3 socket.
            # Pad (X12, Y4) is strictly Pin 2 GND with 0 Ohm connection to Common GND.

            # --------------------------------------------------------------------------
            # OFFICIAL ISO 7200 TITLE BLOCK (BOTTOM VIEW CANVAS)
            # --------------------------------------------------------------------------
            # Title Block Border Box: X = -1.2 to 21.2, Y = -4.0 to -1.0
            tb_outer = patches.Rectangle((-1.2, -4.0), 22.4, 3.0, linewidth=1.5,
                                         edgecolor='#475569', facecolor='#0B1120', zorder=14)
            ax.add_patch(tb_outer)
            # Internal Dividers
            ax.plot([-1.2, 21.2], [-2.3, -2.3], color='#334155', lw=1.0, zorder=15)
            ax.plot([12.5, 12.5], [-4.0, -1.0], color='#334155', lw=1.0, zorder=15)
            ax.plot([17.5, 17.5], [-4.0, -1.0], color='#334155', lw=1.0, zorder=15)

            # Compartment 1: Institution & Engineering Hub
            ax.text(-0.8, -1.5, "UNIVERSITAS MUHAMMADIYAH PROF. DR. HAMKA", color='#F8FAFC',
                    fontsize=8.5, weight='bold', zorder=16)
            ax.text(-0.8, -2.0, "PRISM ENGINEERING HUB — LABORATORIUM TEKNIK", color='#94A3B8',
                    fontsize=7.0, style='italic', zorder=16)

            # Compartment 2: Drawing Title & Core Invariants
            ax.text(-0.8, -2.8, "BCO SENTRY NODE v1.1 — PERFBOARD SOLDER TRACK ARCHITECTURE", 
                    color='#38BDF8', fontsize=7.8, weight='bold', zorder=16)
            ax.text(-0.8, -3.4, "• STAR GROUND: J1:2 GND routes via outer bus X1 -> zero short circuit to ADC Sense.",
                    color='#4ADE80', fontsize=6.8, zorder=16)
            ax.text(-0.8, -3.85, "• PRE-DIODE: R1 (X3,Y5)->(X3,Y4)->(X9,Y4)->(X9,Y3). D2 clamp locked at X13.",
                    color='#CBD5E1', fontsize=6.8, zorder=16)

            # Compartment 3: Author & Engineering Standards
            ax.text(12.8, -1.5, "AUTHOR: Ahmad Rifa'i Wibisono", color='#F8FAFC', fontsize=7.0, weight='bold', zorder=16)
            ax.text(12.8, -2.0, "NIM: 2201015024 (UHAMKA)", color='#94A3B8', fontsize=6.5, zorder=16)
            ax.text(12.8, -2.8, "PROYEKSI: Sudut Ketiga (3rd Angle)", color='#CBD5E1', fontsize=6.5, zorder=16)
            ax.text(12.8, -3.5, "TOLERANSI: ISO 2768-m | SKALA: 1:1", color='#CBD5E1', fontsize=6.5, zorder=16)

            # Compartment 4: Revision, Date, Sheet, Standard
            ax.text(17.8, -1.5, "REV: v1.1", color='#FBBF24', fontsize=8.0, weight='bold', zorder=16)
            ax.text(17.8, -2.0, "DATE: 2026-10-31", color='#CBD5E1', fontsize=6.5, zorder=16)
            ax.text(17.8, -2.8, "SHEET: 2 / 2", color='#CBD5E1', fontsize=6.8, weight='bold', zorder=16)
            ax.text(17.8, -3.5, "ISO 7200 / SNI", color='#60A5FA', fontsize=6.8, weight='bold', zorder=16)

    plt.tight_layout()
    plt.savefig(str(layout_svg), bbox_inches='tight', facecolor=fig.get_facecolor())
    plt.savefig(str(layout_png), dpi=300, bbox_inches='tight', facecolor=fig.get_facecolor())
    plt.close()

    # Sync raster output
    synced_layout_png = HARDWARE_DIR / "bco_sentry_perfboard_layout_synced.png"
    shutil.copyfile(str(layout_png), str(synced_layout_png))

    print(f"  [SAVED] Perfboard Layout SVG : {layout_svg}")
    print(f"  [SAVED] Perfboard Layout PNG : {layout_png}")
    print(f"  [SAVED] Synced Layout PNG    : {synced_layout_png}\n")


# ======================================================================================
# MAIN EXECUTION ENTRYPOINT
# ======================================================================================
if __name__ == "__main__":
    print("=" * 80)
    print("BCO SENTRY HARDWARE AUTOMATION GENERATOR (v1.1)")
    print("=" * 80)
    verify_electrical_parameters()
    generate_circuit_schematic()
    generate_perfboard_layout()
    print("=" * 80)
    print("AUTOMATION COMPLETE: All v1.1 diagrams successfully generated.")
    print("=" * 80)
