"""
generate_perfboard_layout.py
========================================================================================
Blackout Contingency Orchestrator (BCO) — Point-to-Point Perfboard Layout & Assembly Map
Drawing Designation : BCO-DWG-BRD-002 (Sheet 2 OF 4)
Target Output       : 
  - cad_and_wiring/board_layout/BCO_PERFBOARD_LAYOUT_v1.0.svg
  - cad_and_wiring/board_layout/BCO_PERFBOARD_LAYOUT_v1.png (300 DPI)
========================================================================================
"""

import sys
import math
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patches as patches

BOARD_DIR = Path(r"C:\Antigravity\BCO-CONTINGENCY\cad_and_wiring\board_layout")
BOARD_DIR.mkdir(parents=True, exist_ok=True)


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


def generate_perfboard_layout():
    print("[2/4] Generating BCO Perfboard Assembly Layout (Sheet 2)...")
    layout_svg = BOARD_DIR / "BCO_PERFBOARD_LAYOUT_v1.0.svg"
    layout_png = BOARD_DIR / "BCO_PERFBOARD_LAYOUT_v1.png"

    # Setup dual-view canvas: Top View and Bottom View
    fig, (ax_top, ax_bot) = plt.subplots(2, 1, figsize=(15, 17), dpi=300,
                                         gridspec_kw={'height_ratios': [15.0, 18.2]})
    fig.patch.set_facecolor('#0B1120') # Deep slate professional darkroom background

    ax_top.set_xlim(-1.8, 21.8)
    ax_top.set_ylim(-1.0, 14.0)

    ax_bot.set_xlim(-1.8, 21.8)
    ax_bot.set_ylim(-4.2, 14.0)

    views = [
        (ax_top, "TOP VIEW: Component Placement & Assembly Architecture (v1.1)", False),
        (ax_bot, "BOTTOM VIEW: Solder Bridge Traces & Zero-Jumper Track Guide (v1.1)", True)
    ]

    for ax, title, is_bottom in views:
        ax.set_facecolor('#0B1120')
        ax.set_aspect('equal')
        ax.axis('off')

        # 1. ABS X5 Enclosure Boundaries
        outer_box = patches.Rectangle((10.0 - 23.62/2, 6.0 - 14.17/2), 23.62, 14.17, 
                                      linewidth=1.8, edgecolor='#475569', facecolor='#1E293B', linestyle=':', zorder=1)
        ax.add_patch(outer_box)
        
        inner_cavity = patches.Rectangle((10.0 - 21.26/2, 6.0 - 11.81/2), 21.26, 11.81, 
                                         linewidth=1.5, edgecolor='#64748B', facecolor='#1E293B', zorder=2)
        ax.add_patch(inner_cavity)

        # 2. Raw FR4 Perfboard Substrate (70 x 50 mm centered at X=10, Y=6)
        fr4_board = patches.Rectangle((10.0 - 27.56/2, 6.0 - 19.69/2), 27.56, 19.69, 
                                      linewidth=2.5, edgecolor='#064E3B', facecolor='#065F46', zorder=3)
        ax.add_patch(fr4_board)

        # 3. Cutting Guide Line (50.0 x 30.0 mm amber dashed box)
        cut_guide = patches.Rectangle((10.0 - 19.685/2, 6.0 - 11.811/2), 19.685, 11.811, 
                                      linewidth=1.5, edgecolor='#F59E0B', facecolor='none', linestyle='--', zorder=6)
        ax.add_patch(cut_guide)
        add_badge_text(ax, 10.0, 12.85, "CUTTING GUIDE: 50.0 x 30.0 mm (Fit for ABS Box X5)", 
                       color='#FBBF24', bg_color='#451A03', edge_color='#F59E0B', fontsize=7.5, weight='bold', zorder=16)

        # Subplot Title
        ax.text(10.0, 13.5, title, color='#F8FAFC', fontsize=11.5, ha='center', weight='bold')

        # 4. Active Core Matrix Pads (X1..X19, Y1..Y11, 2.54mm Grid)
        for x in range(1, 20):
            for y in range(1, 12):
                pad = plt.Circle((x, y), 0.40, color='#D97706', ec='#B45309', lw=0.7, zorder=7)
                hole = plt.Circle((x, y), 0.20, color='#042F2E', zorder=8)
                ax.add_patch(pad)
                ax.add_patch(hole)

        # Dual Axes Coordinates
        for x in range(1, 20):
            add_coord_badge(ax, x, 12.2, f"X{x}", color='#E0F2FE', fontsize=7.5, weight='bold')
            add_coord_badge(ax, x, -0.2, f"X{x}", color='#E0F2FE', fontsize=7.5, weight='bold')

        for y in range(1, 12):
            add_coord_badge(ax, -0.6, y, f"Y{y}", color='#E0F2FE', fontsize=7.5, weight='bold')
            add_coord_badge(ax, 20.6, y, f"Y{y}", color='#E0F2FE', fontsize=7.5, weight='bold')

        # 5. View-Specific Drawings
        if not is_bottom:
            # ------------------------------------------------------------------
            # TOP VIEW: COMPONENT PLACEMENT
            # ------------------------------------------------------------------
            # J1: KF301-2P Terminal Block at X=1.5..3.5, Y=5 & Y=7
            j1_body = patches.Rectangle((0.6, 3.8), 2.8, 4.4, linewidth=1.5,
                                        edgecolor='#1E40AF', facecolor='#2563EB', zorder=9)
            ax.add_patch(j1_body)
            ax.add_patch(plt.Circle((2, 5), 0.55, color='#94A3B8', ec='#1E293B', lw=1.0, zorder=10))
            ax.add_patch(plt.Circle((2, 7), 0.55, color='#94A3B8', ec='#1E293B', lw=1.0, zorder=10))
            
            add_badge_text(ax, 2.0, 8.5, "J1: KF301-2P (Vin 5V PLN)", color='#60A5FA', edge_color='#2563EB', fontsize=8.0)
            add_badge_text(ax, 1.3, 5.0, "Vin (+5V)", color='#EF4444', bg_color='#0F172A', edge_color='#DC2626', fontsize=6.8)
            add_badge_text(ax, 1.3, 7.0, "GND", color='#60A5FA', bg_color='#0F172A', edge_color='#2563EB', fontsize=6.8)

            # D1: 1N5819 Schottky Diode (X=3 to X=5, Y=5)
            ax.plot([3, 5], [5, 5], color='#CBD5E1', lw=2.5, zorder=9)
            d1_body = patches.Rectangle((3.5, 4.7), 1.0, 0.6, color='#0F172A', ec='#334155', lw=1.0, zorder=10)
            ax.add_patch(d1_body)
            ax.plot([4.3, 4.3], [4.7, 5.3], color='#E2E8F0', lw=2.0, zorder=11) # Cathode band
            add_badge_text(ax, 4.0, 5.7, "D1: 1N5819 (Schottky)", color='#FDE047', edge_color='#CA8A04', fontsize=7.5)

            # R1: 10k 1% Pre-D1 Sense Resistor (X3, Y4 to X9, Y4)
            ax.plot([3, 9], [4, 4], color='#CBD5E1', lw=2.0, zorder=9)
            ax.plot([3, 9], [4, 4], 'o', color='#38BDF8', markersize=4, zorder=12)
            r1_body = patches.Rectangle((5.2, 3.7), 1.6, 0.6, color='#0284C7', ec='#0369A1', lw=1.0, zorder=10)
            ax.add_patch(r1_body)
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

            # R_LED: 1k (X=8, Y=5 to Y=6) & LED1 (X=8, Y=6 to Y=7)
            ax.plot([8, 8], [5, 6], color='#CBD5E1', lw=1.8, zorder=9)
            r_led_body = patches.Rectangle((7.75, 5.2), 0.5, 0.6, color='#D97706', ec='#78350F', lw=0.8, zorder=10)
            ax.add_patch(r_led_body)
            add_badge_text(ax, 8.0, 4.8, "R_LED (1kΩ 1/4W)", color='#FCD34D', edge_color='#D97706', fontsize=7.0)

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

            # D2 Clamping: 1N4148 Clamp Diode (Locked at X=13, Y=3 to Y=4)
            ax.plot([13, 13], [3, 4], color='#CBD5E1', lw=1.8, zorder=9)
            d2_body = patches.Rectangle((12.75, 3.12), 0.5, 0.44, color='#EA580C', ec='#9A3412', lw=0.8, zorder=10)
            ax.add_patch(d2_body)
            ax.plot([12.75, 13.25], [3.45, 3.45], color='#000000', lw=1.6, zorder=11)
            add_badge_text(ax, 13.0, 2.3, "D2: 1N4148 (3V3 Clamp)\n[Anode Y3 -> Cathode Y4 (Pin 3)]", 
                           color='#F59E0B', edge_color='#EA580C', fontsize=6.8, ha='center')

            # ESP32-C3 SuperMini Module DIP-16 Socket Headers (Y=4 and Y=10)
            hdr_a = patches.Rectangle((10.6, 3.6), 7.8, 0.8, color='#1E293B', ec='#64748B', lw=1.2, zorder=9)
            hdr_b = patches.Rectangle((10.6, 9.6), 7.8, 0.8, color='#1E293B', ec='#64748B', lw=1.2, zorder=9)
            ax.add_patch(hdr_a)
            ax.add_patch(hdr_b)

            mcu_body = patches.Rectangle((11.0, 4.3), 7.2, 5.4, color='#312E81', ec='#6366F1', lw=1.5, zorder=10)
            ax.add_patch(mcu_body)
            add_badge_text(ax, 14.5, 7.0, "ESP32-C3 SuperMini\n(Socketed DIP-16 MCU)", color='#FFFFFF', 
                           bg_color='#312E81', edge_color='#6366F1', fontsize=8.0, weight='bold')

            usb_c = patches.Rectangle((17.2, 6.2), 1.2, 1.6, color='#94A3B8', ec='#475569', lw=1.0, zorder=11)
            ax.add_patch(usb_c)
            add_badge_text(ax, 17.8, 7.0, "USB-C", color='#CBD5E1', bg_color='#1E293B', edge_color='#475569', fontsize=6.2, weight='bold')

            # Pin Callouts Header A (Y=4)
            add_badge_text(ax, 11, 4.0, "5V", color='#EF4444', bg_color='#1E1E2E', edge_color='#DC2626', fontsize=7.0, zorder=16)
            add_badge_text(ax, 12, 4.0, "GND", color='#60A5FA', bg_color='#1E1E2E', edge_color='#2563EB', fontsize=6.5, zorder=16)
            add_badge_text(ax, 13, 4.0, "3V3", color='#FBBF24', bg_color='#1E1E2E', edge_color='#D97706', fontsize=6.5, zorder=16)
            add_badge_text(ax, 14, 4.0, "IO0", color='#94A3B8', bg_color='#1E1E2E', edge_color='#475569', fontsize=5.8, zorder=16)
            add_badge_text(ax, 15, 4.0, "IO1", color='#94A3B8', bg_color='#1E1E2E', edge_color='#475569', fontsize=5.8, zorder=16)
            add_badge_text(ax, 16, 4.0, "IO2", color='#34D399', bg_color='#1E1E2E', edge_color='#059669', fontsize=7.0, zorder=16)
            add_badge_text(ax, 17, 4.0, "IO3", color='#94A3B8', bg_color='#1E1E2E', edge_color='#475569', fontsize=5.8, zorder=16)
            add_badge_text(ax, 18, 4.0, "IO4", color='#94A3B8', bg_color='#1E1E2E', edge_color='#475569', fontsize=5.8, zorder=16)

            # Pin Callouts Header B (Y=10)
            add_badge_text(ax, 11, 10.0, "TX", color='#94A3B8', bg_color='#1E1E2E', edge_color='#475569', fontsize=5.8, zorder=16)
            add_badge_text(ax, 12, 10.0, "RX", color='#94A3B8', bg_color='#1E1E2E', edge_color='#475569', fontsize=5.8, zorder=16)
            add_badge_text(ax, 13, 10.0, "I10", color='#94A3B8', bg_color='#1E1E2E', edge_color='#475569', fontsize=5.8, zorder=16)
            add_badge_text(ax, 14, 10.0, "IO9", color='#94A3B8', bg_color='#1E1E2E', edge_color='#475569', fontsize=5.8, zorder=16)
            add_badge_text(ax, 15, 10.0, "IO8", color='#94A3B8', bg_color='#1E1E2E', edge_color='#475569', fontsize=5.8, zorder=16)
            add_badge_text(ax, 16, 10.0, "IO7", color='#94A3B8', bg_color='#1E1E2E', edge_color='#475569', fontsize=5.8, zorder=16)
            add_badge_text(ax, 17, 10.0, "IO6", color='#94A3B8', bg_color='#1E1E2E', edge_color='#475569', fontsize=5.8, zorder=16)
            add_badge_text(ax, 18, 10.0, "IO5", color='#94A3B8', bg_color='#1E1E2E', edge_color='#475569', fontsize=5.8, zorder=16)

        else:
            # ------------------------------------------------------------------
            # BOTTOM VIEW: SOLDER TRACES & PUDDLES
            # ------------------------------------------------------------------
            # TRACE 1A: Pre-D1 Vin Tap (RED / AMBER)
            ax.plot([2, 3], [5, 5], color='#EF4444', lw=5.5, solid_capstyle='round', zorder=9)
            ax.plot([3, 3], [5, 4], color='#F59E0B', lw=5.5, solid_capstyle='round', zorder=9)
            for px, py in [(2, 5), (3, 5), (3, 4)]:
                add_solder_puddle(ax, px, py, '#EF4444' if py == 5 else '#F59E0B')
            add_badge_text(ax, 2.2, 3.4, "TRACE 1A: PRE-D1 TAP\n(J1:1 / D1A -> R1+ [X3, Y4])", 
                           color='#FDE047', bg_color='#0F172A', edge_color='#D97706', fontsize=6.8)

            # TRACE 1B: +5V Protected Power Rail (RED)
            ax.plot([5, 11, 11], [5, 5, 4], color='#EF4444', lw=5.5, solid_capstyle='round', zorder=9)
            for px, py in [(5, 5), (6, 5), (7, 5), (8, 5), (9, 5), (10, 5), (11, 5), (11, 4)]:
                add_solder_puddle(ax, px, py, '#EF4444')
            add_badge_text(ax, 6.5, 4.3, "TRACE 1B: +5V PROTECTED POWER BUS", 
                           color='#F87171', bg_color='#1E1E2E', edge_color='#DC2626', fontsize=7.5)

            add_solder_puddle(ax, 8, 6, '#94A3B8')
            add_badge_text(ax, 8.8, 6.0, "PAD (X8, Y6):\nR_LED - LED1 JUNCTION", 
                           color='#CBD5E1', bg_color='#0F172A', edge_color='#475569', fontsize=6.0, ha='left')

            # TRACE 2: Ground Bus (BLUE)
            ax.plot([2, 12, 12], [7, 7, 4], color='#3B82F6', lw=5.5, solid_capstyle='round', zorder=9)
            for px, py in [(2, 7), (6, 7), (7, 7), (8, 7), (9, 7), (10, 7), (11, 7), (12, 7), (12, 6), (12, 5), (12, 4)]:
                add_solder_puddle(ax, px, py, '#3B82F6')
            add_badge_text(ax, 5.0, 7.8, "TRACE 2A: MAIN STAR COMMON GND BUS", 
                           color='#60A5FA', bg_color='#0F172A', edge_color='#2563EB', fontsize=7.5)
            add_badge_text(ax, 12.0, 5.0, "PAD X12: PURE GND (0.00Ω)\n[NO BRIDGE TO X13]", 
                           color='#93C5FD', bg_color='#0F172A', edge_color='#3B82F6', fontsize=6.5)

            # Trace 2B: Lower GND return via outer column X1 down to row Y1
            ax.plot([2, 1, 1, 11, 11], [7, 7, 1, 1, 2], color='#3B82F6', lw=5.5, solid_capstyle='round', zorder=9)
            for px, py in [(1, 7), (1, 6), (1, 5), (1, 4), (1, 3), (1, 2), (1, 1),
                           (2, 1), (3, 1), (4, 1), (5, 1), (6, 1), (7, 1), (8, 1), (9, 1), (10, 1),
                           (11, 1), (11, 2)]:
                add_solder_puddle(ax, px, py, '#3B82F6')
            add_badge_text(ax, 5.5, 0.4, "TRACE 2B: SENSE GND RETURN (VIA X1 OUTER BUS — ZERO CROSSING)", 
                           color='#93C5FD', bg_color='#0F172A', edge_color='#3B82F6', fontsize=6.5)

            # TRACE 3: ADC Sense Node (GREEN)
            ax.plot([9, 9], [4, 3], color='#10B981', lw=5.5, solid_capstyle='round', zorder=9)
            ax.plot([9, 13], [3, 3], color='#10B981', lw=5.5, solid_capstyle='round', zorder=9)
            ax.plot([13, 16, 16], [3, 3, 4], color='#10B981', lw=5.5, solid_capstyle='round', zorder=9)
            for px, py in [(9, 4), (9, 3), (10, 3), (11, 3), (12, 3), (13, 3), (14, 3), (15, 3), (16, 3), (16, 4)]:
                add_solder_puddle(ax, px, py, '#10B981')
            
            add_solder_puddle(ax, 13, 4, '#F59E0B') # D2 Cathode to Pin 3 (3V3)
            add_badge_text(ax, 13.0, 4.6, "PAD (X13, Y4):\nD2 CATHODE + PIN 3 (3V3)", 
                           color='#FDE047', bg_color='#0F172A', edge_color='#D97706', fontsize=6.2)
            add_badge_text(ax, 13.5, 2.2, "TRACE 3: GPIO 2 ADC SENSE BUS (Y3)\n[R1 (X9,Y4->Y3) -> R2 -> C3 -> D2 (X13,Y3) -> IO2]", 
                           color='#34D399', bg_color='#064E3B', edge_color='#059669', fontsize=7.2)

            # ------------------------------------------------------------------
            # OFFICIAL ISO 7200 TITLE BLOCK (BOTTOM VIEW CANVAS)
            # ------------------------------------------------------------------
            tb_outer = patches.Rectangle((-1.2, -4.0), 22.4, 3.0, linewidth=1.5,
                                         edgecolor='#475569', facecolor='#0B1120', zorder=14)
            ax.add_patch(tb_outer)
            ax.plot([-1.2, 21.2], [-2.3, -2.3], color='#334155', lw=1.0, zorder=15)
            ax.plot([12.5, 12.5], [-4.0, -1.0], color='#334155', lw=1.0, zorder=15)
            ax.plot([17.5, 17.5], [-4.0, -1.0], color='#334155', lw=1.0, zorder=15)

            # Compartment 1: Institution & Engineering Hub
            ax.text(-0.8, -1.5, "UNIVERSITAS MUHAMMADIYAH PROF. DR. HAMKA", color='#F8FAFC',
                    fontsize=8.5, weight='bold', zorder=16)
            ax.text(-0.8, -2.0, "PRISM ENGINEERING HUB — STANDAR GAMTEK ISO 7200 / SNI", color='#94A3B8',
                    fontsize=7.0, style='italic', zorder=16)

            # Compartment 2: Drawing Title & Core Invariants
            ax.text(-0.8, -2.8, "BCO SENTRY NODE — POINT-TO-POINT PERFBOARD LAYOUT (DOC: BCO-DWG-BRD-002)", 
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
            ax.text(17.8, -2.8, "SHEET: 2 / 4", color='#CBD5E1', fontsize=7.5, weight='bold', zorder=16)
            ax.text(17.8, -3.5, "ISO 7200 / SNI", color='#60A5FA', fontsize=6.8, weight='bold', zorder=16)

    plt.tight_layout()
    plt.savefig(str(layout_svg), bbox_inches='tight', facecolor=fig.get_facecolor())
    plt.savefig(str(layout_png), dpi=300, bbox_inches='tight', facecolor=fig.get_facecolor())
    plt.close()

    print(f"  [OK] Saved SVG : {layout_svg} ({layout_svg.stat().st_size} bytes)")
    print(f"  [OK] Saved PNG : {layout_png} ({layout_png.stat().st_size} bytes)")

if __name__ == "__main__":
    generate_perfboard_layout()
