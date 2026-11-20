"""
generate_schematic.py
========================================================================================
Blackout Contingency Orchestrator (BCO) — Electrical Schematic Generator (Sheet 1)
Drawing Designation : BCO-DWG-ELEC-001 (KiCad 10 / IEC/IEEE Standard)
Target Output       : 
  - cad_and_wiring/schematics/BCO_SCHEMATIC_v1.0.svg
  - cad_and_wiring/schematics/BCO_SCHEMATIC_v1.0.pdf
========================================================================================
"""

import sys
import shutil
import subprocess
from pathlib import Path

SCHEMATICS_DIR = Path(r"C:\Antigravity\BCO-CONTINGENCY\cad_and_wiring\schematics")
SCHEMATICS_DIR.mkdir(parents=True, exist_ok=True)

KICAD_CLI = r"C:\Program Files\KiCad\10.0\bin\kicad-cli.exe"
WORKSHEET = r"C:\Antigravity\PRISM_ENGINEERING_HUB\05_DRAWING_STANDARDS\02_KiCad_Worksheets\uhamka_prism.kicad_wks"
SCH_SOURCE = Path(r"C:\Antigravity\BCO-CONTINGENCY\hardware\bco_sentry_schematic.kicad_sch")

def generate_schematic():
    print("[1/4] Generating BCO Electrical Schematic (KiCad 10 / IEC/IEEE)...")
    
    svg_path = SCHEMATICS_DIR / "BCO_SCHEMATIC_v1.0.svg"
    pdf_path = SCHEMATICS_DIR / "BCO_SCHEMATIC_v1.0.pdf"
    
    if Path(KICAD_CLI).exists() and SCH_SOURCE.exists():
        # Export PDF directly via kicad-cli sch export pdf
        res_pdf = subprocess.run([
            KICAD_CLI, "sch", "export", "pdf",
            "--drawing-sheet", WORKSHEET,
            "-o", str(pdf_path),
            str(SCH_SOURCE)
        ], capture_output=True, text=True)
        if res_pdf.returncode != 0:
            print(f"  [ERROR] kicad-cli sch export pdf failed: {res_pdf.stderr}")
            sys.exit(res_pdf.returncode)
        
        # Export SVG via kicad-cli sch export svg
        tmp_svg_dir = SCHEMATICS_DIR / "_tmp_kicad_svg"
        tmp_svg_dir.mkdir(parents=True, exist_ok=True)
        res_svg = subprocess.run([
            KICAD_CLI, "sch", "export", "svg",
            "--drawing-sheet", WORKSHEET,
            "-o", str(tmp_svg_dir),
            str(SCH_SOURCE)
        ], capture_output=True, text=True)
        if res_svg.returncode != 0:
            print(f"  [ERROR] kicad-cli sch export svg failed: {res_svg.stderr}")
            sys.exit(res_svg.returncode)
            
        gen_svgs = list(tmp_svg_dir.glob("*.svg"))
        if gen_svgs:
            shutil.copy2(gen_svgs[0], svg_path)
        shutil.rmtree(tmp_svg_dir, ignore_errors=True)
        
        print(f"  [OK] Saved KiCad 10 Vector SVG : {svg_path} ({svg_path.stat().st_size} bytes)")
        print(f"  [OK] Saved KiCad 10 Vector PDF : {pdf_path} ({pdf_path.stat().st_size} bytes)")
    else:
        # Fallback to copying hardware schematic exports if kicad-cli is unavailable
        src_svg = Path(r"C:\Antigravity\BCO-CONTINGENCY\hardware\bco_sentry_schematic.svg")
        src_pdf = Path(r"C:\Antigravity\BCO-CONTINGENCY\hardware\bco_sentry_schematic.pdf")
        if src_svg.exists() and src_pdf.exists():
            shutil.copy2(src_svg, svg_path)
            shutil.copy2(src_pdf, pdf_path)
            print(f"  [OK] Synced KiCad Vector SVG : {svg_path} ({svg_path.stat().st_size} bytes)")
            print(f"  [OK] Synced KiCad Vector PDF : {pdf_path} ({pdf_path.stat().st_size} bytes)")
        else:
            raise FileNotFoundError("Neither KiCad CLI nor pre-generated schematic exports were found.")

if __name__ == "__main__":
    generate_schematic()
