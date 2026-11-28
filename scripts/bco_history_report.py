"""
BCO Subsystem: Forensic History Summary CLI & Markdown Reporter (bco_history_report.py)
Reads C:\\Contingency_Backup\\Logs\\bco_history.jsonl and prints KPIs + recent events,
with optional JSON output or Markdown summary export.
"""

import argparse
import json
import os
import sys
from datetime import datetime
from typing import Any, Dict

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(SCRIPT_DIR)
SRC_DIR = os.path.join(REPO_ROOT, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from audit_logger import summarize_history  # noqa: E402
from version import BCO_DISPLAY_NAME, BCO_VERSION  # noqa: E402


def render_markdown_report(summary: Dict[str, Any]) -> str:
    """Builds a clean Markdown summary report from summarize_history() output."""
    now_wib = datetime.now().strftime("%Y-%m-%d %H:%M:%S WIB")
    lines = [
        f"# Blackout Contingency Orchestrator — Forensic History Summary",
        "",
        f"- **Release:** `{BCO_DISPLAY_NAME}` (`v{BCO_VERSION}`)",
        f"- **Generated At:** `{now_wib}`",
        f"- **Log Directory:** `{summary.get('log_dir', '')}`",
        "",
        "## Operational KPIs",
        "",
        "| Metric | Count |",
        "| :--- | ---: |",
        f"| Total Recorded Events | {summary.get('total_events', 0)} |",
        f"| Boot Autoruns (`SYSTEM_BOOT_AUTORUN`) | {summary.get('total_boot_autoruns', 0)} |",
        f"| Manual Starts (`DAEMON_STARTED_MANUAL`) | {summary.get('total_manual_starts', 0)} |",
        f"| Sentry Re-Arms (`SENTRY_REARMED`) | {summary.get('total_rearms', 0)} |",
        f"| Total BCO Protocol Triggers | {summary.get('total_triggers', 0)} |",
        f"| Real OS Shutdowns Executed | {summary.get('total_real_shutdowns', 0)} |",
        f"| PLN Flicker Auto-Cancels (`AUTO_CANCELLED_RECOVERED`) | {summary.get('total_auto_cancelled_recoveries', 0)} |",
        f"| Manual OS Shutdowns Detected | {summary.get('total_manual_os_shutdowns', 0)} |",
        f"| System Sleep Suspends | {summary.get('total_sleep_suspends', 0)} |",
        f"| System Sleep Resumes | {summary.get('total_sleep_resumes', 0)} |",
        f"| Office Documents Saved | {summary.get('total_office_docs_saved', 0)} |",
        f"| Total App Processes Mitigated | {summary.get('total_apps_mitigated', 0)} |",
        f"| Active Audit JSON Files | {summary.get('audit_files_count', 0)} |",
        "",
        "## Trigger Outcomes",
        "",
    ]
    outcomes = summary.get("trigger_outcomes") or {}
    if outcomes:
        lines.append("| Outcome | Count |")
        lines.append("| :--- | ---: |")
        for k, v in sorted(outcomes.items(), key=lambda kv: (-kv[1], kv[0])):
            lines.append(f"| `{k}` | {v} |")
    else:
        lines.append("_No trigger events recorded yet._")

    lines.extend(["", f"## Recent Events (Last {len(summary.get('recent_events') or [])})", ""])
    lines.append("| Timestamp (WIB) | Version | Host | Event Type | Summary |")
    lines.append("| :--- | :---: | :--- | :--- | :--- |")
    for ev in summary.get("recent_events") or []:
        ts = str(ev.get("timestamp_wib", "-")).replace("|", "/")
        ver = str(ev.get("bco_version") or "legacy").replace("|", "/")
        host = str(ev.get("host", "-")).replace("|", "/")
        etype = str(ev.get("event_type", "-")).replace("|", "/")
        desc = str(ev.get("summary", "-")).replace("|", "/").replace("\n", " ")
        lines.append(f"| `{ts}` | `{ver}` | `{host}` | `{etype}` | {desc} |")
    lines.append("")
    return "\n".join(lines)


def format_terminal_report(summary: Dict[str, Any]) -> str:
    """Builds a concise UTF-8 terminal report."""
    sep = "=" * 72
    lines = [
        sep,
        f"  {BCO_DISPLAY_NAME} — Forensic History Report",
        f"  Log Directory : {summary.get('log_dir', '')}",
        sep,
        f"  Total Events            : {summary.get('total_events', 0)}",
        f"  Boot Autoruns           : {summary.get('total_boot_autoruns', 0)}",
        f"  Manual Starts           : {summary.get('total_manual_starts', 0)}",
        f"  Sentry Re-Arms          : {summary.get('total_rearms', 0)}",
        f"  BCO Triggers            : {summary.get('total_triggers', 0)}",
        f"  Real OS Shutdowns       : {summary.get('total_real_shutdowns', 0)}",
        f"  PLN Flicker Auto-Cancel : {summary.get('total_auto_cancelled_recoveries', 0)}",
        f"  System Sleep / Resume   : {summary.get('total_sleep_suspends', 0)} / {summary.get('total_sleep_resumes', 0)}",
        f"  Office Docs Saved       : {summary.get('total_office_docs_saved', 0)}",
        f"  Processes Mitigated     : {summary.get('total_apps_mitigated', 0)}",
        f"  Audit JSON Reports      : {summary.get('audit_files_count', 0)}",
        "-" * 72,
        f"  Recent {len(summary.get('recent_events') or [])} Events:",
    ]
    for ev in summary.get("recent_events") or []:
        ver = ev.get("bco_version") or "legacy"
        lines.append(
            f"  [{ev.get('timestamp_wib', '-')}] [v{ver}] [{ev.get('event_type', '-')}] {ev.get('summary', '')}"
        )
    lines.append(sep)
    return "\n".join(lines)


def main() -> int:
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    parser = argparse.ArgumentParser(description=f"{BCO_DISPLAY_NAME} History Summary CLI")
    parser.add_argument("--log-dir", default=r"C:\Contingency_Backup\Logs", help="BCO Logs directory")
    parser.add_argument("--limit", type=int, default=15, help="Number of recent events to display")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Print JSON summary")
    parser.add_argument("--export-md", action="store_true", help="Write BCO_History_Summary.md into --log-dir")
    args = parser.parse_args()

    summary = summarize_history(log_dir=args.log_dir, recent_limit=args.limit)
    if args.export_md:
        os.makedirs(args.log_dir, exist_ok=True)
        md_path = os.path.join(args.log_dir, "BCO_History_Summary.md")
        with open(md_path, "w", encoding="utf-8") as mf:
            mf.write(render_markdown_report(summary))
        summary["markdown_report_path"] = md_path

    if args.as_json:
        print(json.dumps(summary, indent=2, ensure_ascii=False))
    else:
        print(format_terminal_report(summary))
        if args.export_md:
            print(f"Markdown summary exported to: {summary.get('markdown_report_path')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
