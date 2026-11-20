"""
generate_system_topology.py
========================================================================================
Blackout Contingency Orchestrator (BCO) — System Topology & Wiring Diagram (Sheet 3)
Drawing Designation : BCO-DWG-SYS-003 (Sheet 3 OF 4)
Target Output       : 
  - cad_and_wiring/schematics/BCO_SYSTEM_TOPOLOGY_v1.0.svg
========================================================================================
"""

from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patches as patches

SCHEMATICS_DIR = Path(r"C:\Antigravity\BCO-CONTINGENCY\cad_and_wiring\schematics")
SCHEMATICS_DIR.mkdir(parents=True, exist_ok=True)

def generate_system_topology():
    print("[3/4] Generating BCO System Topology & Network Wiring Diagram (Sheet 3)...")
    
    fig, ax = plt.subplots(figsize=(16, 10), dpi=300)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis('off')
    
    # Background Outer Border
    border = patches.Rectangle((1, 1), 98, 98, fill=False, edgecolor='#37474F', linewidth=1.8)
    ax.add_patch(border)
    
    # Header Banner
    ax.add_patch(patches.Rectangle((1, 93), 98, 6, facecolor='#1A237E', edgecolor='none'))
    ax.text(50, 96, "BLACKOUT CONTINGENCY ORCHESTRATOR (BCO) — SISTEM TOPOLOGI & DIAGRAM PENGKAWATAN",
            color='white', fontsize=12, fontweight='bold', ha='center', va='center')
    
    # -----------------------------------------------------------------------------
    # 1. NON-UPS POWER DOMAIN (LEFT COLUMN)
    # -----------------------------------------------------------------------------
    non_ups_box = patches.Rectangle((3, 35), 45, 55, facecolor='#FFEBEE', edgecolor='#C62828', linestyle='--', linewidth=1.5)
    ax.add_patch(non_ups_box)
    ax.text(5, 87.5, "DOMAIN 1: DAYA JALA LISTRIK PLN (NON-UPS / SENSING PLANE)", color='#B71C1C', fontsize=10, fontweight='bold')
    ax.text(5, 85.5, "Catu daya langsung dari jaringan PLN rumah (Mati seketika saat blackout)", color='#D32F2F', fontsize=8, fontstyle='italic')
    
    # AC Wall Outlet 220V
    outlet_box = patches.Rectangle((6, 70), 16, 12, facecolor='#FFFFFF', edgecolor='#B71C1C', linewidth=1.5)
    ax.add_patch(outlet_box)
    ax.text(14, 78, "STOPKONTAK PLN\n220V AC 50Hz", color='#B71C1C', fontsize=8.5, fontweight='bold', ha='center', va='center')
    ax.text(14, 73, "Jalur Dinding Non-UPS", color='#546E7A', fontsize=7.5, ha='center', va='center')
    
    # Branch 1: Home Wi-Fi Router
    router_box = patches.Rectangle((28, 70), 18, 12, facecolor='#E8EAF6', edgecolor='#283593', linewidth=1.5)
    ax.add_patch(router_box)
    ax.text(37, 78, "ROUTER WI-FI RUMAH\nIP: 192.168.1.1", color='#1A237E', fontsize=8.5, fontweight='bold', ha='center', va='center')
    ax.text(37, 73, "Default Gateway\n(Non-UPS Powered)", color='#455A64', fontsize=7.5, ha='center', va='center')
    
    # AC Wire from Outlet to Router
    ax.annotate("", xy=(28, 76), xytext=(22, 76),
                arrowprops=dict(arrowstyle="->", color='#C62828', lw=2.0))
    ax.text(25, 78, "220V AC", color='#C62828', fontsize=7, fontweight='bold', ha='center')
    
    # Branch 2: AC-to-DC 5V Adapter
    adapter_box = patches.Rectangle((6, 45), 16, 14, facecolor='#FFFFFF', edgecolor='#E65100', linewidth=1.5)
    ax.add_patch(adapter_box)
    ax.text(14, 54, "ADAPTOR AC/DC\n5V 1.0A (USB)", color='#E65100', fontsize=8.5, fontweight='bold', ha='center', va='center')
    ax.text(14, 48.5, "Input: 100-240V AC\nOutput: 5.0V DC", color='#546E7A', fontsize=7.5, ha='center', va='center')
    
    # Wire from Outlet to Adapter
    ax.annotate("", xy=(14, 59), xytext=(14, 70),
                arrowprops=dict(arrowstyle="->", color='#C62828', lw=2.0))
    
    # Branch 3: BCO Sentry Node (ESP32-C3 SuperMini)
    sentry_box = patches.Rectangle((28, 43), 18, 18, facecolor='#E8F5E9', edgecolor='#2E7D32', linewidth=2.0)
    ax.add_patch(sentry_box)
    ax.text(37, 57, "BCO SENTRY NODE\n(ESP32-C3 SuperMini)", color='#1B5E20', fontsize=9, fontweight='bold', ha='center', va='center')
    ax.text(37, 52, "• Terminal KF301-2P\n• Divider R1=10k, R2=18k\n• LPF C3=100nF, D2 Clamp\n• UDP 4Hz Broadcast", 
            color='#2E7D32', fontsize=7.5, ha='center', va='center')
    ax.text(37, 45.5, "Kapasitor C1 = 100µF\n(t_holdup ≈ 0.58 ms)", color='#C62828', fontsize=7, fontweight='bold', ha='center', va='center')
    
    # Wire from Adapter to Sentry Node
    ax.annotate("", xy=(28, 52), xytext=(22, 52),
                arrowprops=dict(arrowstyle="->", color='#E65100', lw=2.5))
    ax.text(25, 54, "+5V DC\n(Kabel 2-Pin)", color='#E65100', fontsize=7, fontweight='bold', ha='center')
    
    # -----------------------------------------------------------------------------
    # 2. UPS PROTECTED WORKSTATION DOMAIN (RIGHT COLUMN)
    # -----------------------------------------------------------------------------
    ups_box = patches.Rectangle((52, 35), 45, 55, facecolor='#E3F2FD', edgecolor='#1565C0', linestyle='--', linewidth=1.5)
    ax.add_patch(ups_box)
    ax.text(54, 87.5, "DOMAIN 2: DAYA CADANGAN BATERAI UPS (ORCHESTRATOR PLANE)", color='#0D47A1', fontsize=10, fontweight='bold')
    ax.text(54, 85.5, "Cadangan daya baterai inverter stasiun kerja (Runtime: 10-15 Menit)", color='#1976D2', fontsize=8, fontstyle='italic')
    
    # Battery UPS System Box
    ups_batt_box = patches.Rectangle((55, 70), 16, 12, facecolor='#FFFFFF', edgecolor='#0D47A1', linewidth=1.5)
    ax.add_patch(ups_batt_box)
    ax.text(63, 78, "UNIT UPS BATERAI\n1200VA / 720W", color='#0D47A1', fontsize=8.5, fontweight='bold', ha='center', va='center')
    ax.text(63, 73, "Output Stabil 220V AC\nBaterai Lead-Acid / LiFePO4", color='#546E7A', fontsize=7.5, ha='center', va='center')
    
    # Workstation AM5 Box
    ws_box = patches.Rectangle((75, 43), 20, 39, facecolor='#FFFFFF', edgecolor='#004D40', linewidth=2.0)
    ax.add_patch(ws_box)
    ax.text(85, 79, "WORKSTATION AM5\n(GOLDENRATIO1618)", color='#004D40', fontsize=9.5, fontweight='bold', ha='center', va='center')
    ax.text(85, 74.5, "Ryzen 5 8600G | 32GB DDR5\nRTX 3050 6GB | IP: 192.168.1.2", color='#00796B', fontsize=7.5, ha='center', va='center')
    
    # Internal Software Modules in Workstation
    modules = [
        ("bco_daemon.py", "Background Listener & Orchestrator\n(Dual Trigger: UDP + Gateway Watcher)", "#E0F2F1", "#004D40"),
        ("office_rescue.py", "Word, Excel & PPT COM Auto-Save\n(Menyimpan dokumen terbuka tanpa data loss)", "#FFF3E0", "#E65100"),
        ("process_manager.py", "Whitelist Enforcement & Kill Non-Whitelisted\n(Melindungi terminal64.exe & proses esensial)", "#FCE4EC", "#C2185B"),
        ("voice_announcer.py", "Windows SAPI 5.4 Speech Synthesizer\n(Alarm vokal darurat asinkron ke speaker)", "#EDE7F6", "#512DA8")
    ]
    for i, (m_title, m_desc, bg_col, b_col) in enumerate(modules):
        my = 67.5 - i * 7.5
        ax.add_patch(patches.Rectangle((76.5, my), 17, 6.5, facecolor=bg_col, edgecolor=b_col, linewidth=1.0))
        ax.text(77.5, my + 4.8, m_title, color=b_col, fontsize=7.5, fontweight='bold')
        ax.text(77.5, my + 2.2, m_desc, color='#37474F', fontsize=6.2)
        
    # AC Wire from UPS to Workstation
    ax.annotate("", xy=(75, 76), xytext=(71, 76),
                arrowprops=dict(arrowstyle="->", color='#0D47A1', lw=2.5))
    ax.text(73, 78, "220V AC\n(UPS Clean)", color='#0D47A1', fontsize=7, fontweight='bold', ha='center')
    
    # -----------------------------------------------------------------------------
    # 3. COMMUNICATION CHANNELS & TELEMETRY FLOW (CENTER ARROWS)
    # -----------------------------------------------------------------------------
    # Channel 1: Wi-Fi UDP 4Hz Datagram from Sentry Node to Workstation
    ax.annotate("", xy=(75, 52), xytext=(46, 52),
                arrowprops=dict(arrowstyle="->", color='#2E7D32', lw=3.0, linestyle='-'))
    ax.text(60.5, 55.5, "TELEMETRI WI-FI 2.4 GHz (PORT UDP 50505)\n4Hz Heartbeat Broadcast | 'MAINS_OK'\nPayload: {device, status, adc_gpio2, seq, uptime}", 
            color='#1B5E20', fontsize=8, fontweight='bold', ha='center', va='center',
            bbox=dict(boxstyle="round,pad=0.3", facecolor='#E8F5E9', edgecolor='#2E7D32', lw=1.2))
    
    # Channel 2: ICMP Echo Watchdog between Workstation and Gateway Router
    ax.annotate("", xy=(46, 76), xytext=(75, 70),
                arrowprops=dict(arrowstyle="<->", color='#1565C0', lw=2.0, linestyle=':'))
    ax.text(60.5, 72, "ICMP PING & SOCKET WATCHDOG\nPolling ke 192.168.1.1 (Interval: 250 ms)\nValidasi Gateway Redundancy", 
            color='#0D47A1', fontsize=7.5, fontweight='bold', ha='center', va='center',
            bbox=dict(boxstyle="round,pad=0.3", facecolor='#E3F2FD', edgecolor='#1565C0', lw=1.0))
    
    # -----------------------------------------------------------------------------
    # 4. CONTINGENCY EXECUTION FLOWCHART (BOTTOM BANNER)
    # -----------------------------------------------------------------------------
    flow_box = patches.Rectangle((3, 14), 94, 19, facecolor='#FAFAFA', edgecolor='#455A64', linewidth=1.5)
    ax.add_patch(flow_box)
    ax.text(5, 30.5, "KRONOLOGI REAKSI KONTINGENSI SAAT PEMADAMAN LISTRIK (DEAD MAN'S SWITCH OPERATION):",
            color='#263238', fontsize=9, fontweight='bold')
    
    flow_steps = [
        ("T = 0 ms\nPLN Padam", "Listrik AC dinding mati.\nAdaptor 5V mati seketika.", "#FFEBEE", "#C62828"),
        ("T ≈ 0.58 ms\nNode Mati", "C1 (100µF) habis.\nESP32-C3 blackout total.", "#FFF3E0", "#E65100"),
        ("T = 750 ms\nDual Trigger Valid", "Workstation miss 3 heartbeat\nDAN Gateway ping timeout.", "#FFFDE7", "#F57F17"),
        ("T = 1.0 s - 10 s\nPre-Alert Alarm", "SAPI Audio Alarm berbunyi.\nCountdown GUI 10s aktif.", "#E8F5E9", "#2E7D32"),
        ("T = 10.0 s\nCOM Auto-Save", "Word, Excel & PPT disimpan ke\nC:\\Contingency_Backup\\", "#E0F2F1", "#00796B"),
        ("T = 12.0 s\nGraceful Shutdown", "Kill proses non-esensial.\nshutdown /s /t 0 eksekusi.", "#EDE7F6", "#512DA8")
    ]
    
    step_w = 14.0
    for idx, (title, desc, f_col, e_col) in enumerate(flow_steps):
        sx = 4.5 + idx * 15.5
        sy = 15.5
        ax.add_patch(patches.Rectangle((sx, sy), step_w, 13.5, facecolor=f_col, edgecolor=e_col, linewidth=1.2))
        ax.text(sx + step_w/2.0, sy + 11.5, title, color=e_col, fontsize=7.5, fontweight='bold', ha='center', va='top')
        ax.text(sx + step_w/2.0, sy + 6.0, desc, color='#37474F', fontsize=6.5, ha='center', va='center')
        if idx < len(flow_steps) - 1:
            ax.annotate("", xy=(sx + step_w + 1.2, sy + 7.0), xytext=(sx + step_w + 0.1, sy + 7.0),
                        arrowprops=dict(arrowstyle="->", color='#455A64', lw=1.5))
            
    # -----------------------------------------------------------------------------
    # 5. TITLE BLOCK
    # -----------------------------------------------------------------------------
    tb_x, tb_y, tb_w, tb_h = 3, 2, 94, 10
    ax.add_patch(patches.Rectangle((tb_x, tb_y), tb_w, tb_h, facecolor='#ECEFF1', edgecolor='#37474F', linewidth=1.5))
    ax.text(tb_x + 2.0, tb_y + 7.5, "PROYEK: BLACKOUT CONTINGENCY ORCHESTRATOR (BCO) — ARSITEKTUR FISIK & JARINGAN", 
            fontsize=9.5, fontweight='bold', color='#263238')
    ax.text(tb_x + 2.0, tb_y + 5.0, "LEMBAR 3: SYSTEM TOPOLOGY & POWER/NETWORK WIRING DIAGRAM (TELEMETRI 50505 UDP & ICMP WATCHDOG)", 
            fontsize=8.5, color='#37474F')
    ax.text(tb_x + 2.0, tb_y + 2.5, "DOC NO: BCO-DWG-SYS-003 | REV: 1.1 | TANGGAL: 2026-10-31 | SHEET 3 OF 4 | STATUS: APPROVED / PRODUCTION", 
            fontsize=8, color='#455A64')
    ax.text(tb_x + 2.0, tb_y + 0.8, "AUTHOR: Ahmad Rifa'i Wibisono (UHAMKA / PRISM HUB) | FAILSAFE ARCHITECTURE: DEAD MAN'S SWITCH", 
            fontsize=7.5, color='#607D8B')

    svg_path = SCHEMATICS_DIR / "BCO_SYSTEM_TOPOLOGY_v1.0.svg"
    plt.tight_layout()
    fig.savefig(str(svg_path), format='svg', bbox_inches='tight')
    plt.close(fig)
    print(f"  [OK] Saved SVG : {svg_path} ({svg_path.stat().st_size} bytes)")

if __name__ == "__main__":
    generate_system_topology()
