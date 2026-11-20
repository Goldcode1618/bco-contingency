"""
generate_all_cad_and_wiring.py
========================================================================================
Blackout Contingency Orchestrator (BCO) — Master Engineering Package Generator
Runs all schematic, wiring, perfboard, and CAD enclosure generators in sequence.
Performs automated verification of outputs (.svg, .pdf, .dxf, .png, .md).
========================================================================================
"""

import sys
import subprocess
from pathlib import Path
import ezdxf

# Ensure UTF-8 output encoding for console
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

SCRIPTS_DIR = Path(__file__).resolve().parent
BASE_DIR = SCRIPTS_DIR.parent

GENERATORS = [
    ("generate_schematic.py", "Lembar 1: Skematik Sirkuit Elektrik (IEC/IEEE)"),
    ("generate_perfboard_layout.py", "Lembar 2: Point-to-Point Perfboard Layout & Assembly Map"),
    ("generate_system_topology.py", "Lembar 3: System Topology & Power/Network Wiring"),
    ("generate_enclosure_cad.py", "Lembar 4: Mechanical Enclosure CAD & Drilling Blueprint")
]

EXPECTED_ARTIFACTS = [
    BASE_DIR / "schematics" / "BCO_SCHEMATIC_v1.0.svg",
    BASE_DIR / "schematics" / "BCO_SCHEMATIC_v1.0.pdf",
    BASE_DIR / "board_layout" / "BCO_PERFBOARD_LAYOUT_v1.0.svg",
    BASE_DIR / "board_layout" / "BCO_PERFBOARD_LAYOUT_v1.png",
    BASE_DIR / "schematics" / "BCO_SYSTEM_TOPOLOGY_v1.0.svg",
    BASE_DIR / "enclosure_cad" / "BCO_ENCLOSURE_CAD_v1.0.svg",
    BASE_DIR / "enclosure_cad" / "BCO_ENCLOSURE_CAD_v1.0.dxf",
    BASE_DIR / "enclosure_cad" / "BCO_ENCLOSURE_CAD_v1.0.md",
    BASE_DIR / "BCO_CAD_AND_WIRING_MASTER.md"
]

def main():
    print("="*80)
    print(" BCO-CONTINGENCY -- MASTER CAD, WIRING, & ENCLOSURE GENERATOR")
    print("="*80)
    
    python_exe = sys.executable
    
    # 1. Execute all generator scripts
    all_success = True
    for script_name, desc in GENERATORS:
        script_path = SCRIPTS_DIR / script_name
        print(f"\n>>> Running: {script_name} ({desc})")
        res = subprocess.run([python_exe, str(script_path)], capture_output=True, text=True)
        print(res.stdout.strip())
        if res.returncode != 0:
            print(f"  [ERROR] {script_name} failed with exit code {res.returncode}:")
            print(res.stderr.strip())
            all_success = False
            
    if not all_success:
        print("\n[ABORT] Salah satu generator gagal dieksekusi.")
        return 1
        
    # 2. Automated Verification of Artifacts
    print("\n" + "="*80)
    print(" VERIFIKASI INTEGRITAS SELURUH ARTEFAK REKAYASA")
    print("="*80)
    
    missing_count = 0
    for art in EXPECTED_ARTIFACTS:
        if art.exists():
            size_kb = art.stat().st_size / 1024.0
            print(f"  [PASS] {art.name:<32} ({size_kb:>7.2f} KB) -> {art.parent.name}/")
        else:
            print(f"  [MISSING] {art.name:<32} -> {art.parent.name}/")
            missing_count += 1
            
    # 3. DXF CAD Verification via ezdxf
    dxf_file = BASE_DIR / "enclosure_cad" / "BCO_ENCLOSURE_CAD_v1.0.dxf"
    if dxf_file.exists():
        try:
            doc = ezdxf.readfile(str(dxf_file))
            insunits = doc.header.get("$INSUNITS", None)
            unit_str = "Millimeter" if insunits == 4 else f"Code {insunits}"
            layer_count = len(doc.layers)
            entity_count = len(list(doc.modelspace()))
            print(f"\n  [DXF AUDIT] Format: {doc.dxfversion} | Unit: {unit_str} ($INSUNITS={insunits}) | Layers: {layer_count} | Entitas: {entity_count}")
        except Exception as e:
            print(f"  [DXF ERROR] Gagal membaca berkas DXF: {e}")
            missing_count += 1
            
    print("\n" + "="*80)
    if missing_count == 0:
        print(" HASIL AUDIT: 100% PASS -- SELURUH ARTEFAK SIAP FABRIKASI & PERAKITAN")
        print("="*80)
        return 0
    else:
        print(f" HASIL AUDIT: {missing_count} BERKAS GAGAL DIVERIFIKASI")
        print("="*80)
        return 2

if __name__ == "__main__":
    sys.exit(main())
