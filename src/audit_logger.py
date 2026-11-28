"""
BCO Subsystem: Structured Audit Logger (audit_logger.py)
Records forensic timeline of blackout events, phase completions, and system actions.
Persists structured JSON reports and appended human-readable logs to C:\\Contingency_Backup\\Logs.
"""

import os
import sys
import json
import socket
import logging
import datetime
import threading
from typing import Dict, Any, List, Optional

try:
    from version import BCO_VERSION
except ImportError:
    BCO_VERSION = "1.1.0"

DEFAULT_LOG_MAX_BYTES = 5 * 1024 * 1024

logger = logging.getLogger("BCO.AuditLogger")
if not logger.handlers:
    logging.basicConfig(level=logging.INFO, format="[%(asctime)s] [%(levelname)s] %(message)s")


def get_wib_timestamp_str() -> str:
    """Return formatted timestamp string in WIB (UTC+7)."""
    # Assuming local workstation is in WIB (Asia/Jakarta)
    now = datetime.datetime.now()
    return now.strftime("%Y-%m-%d %H:%M:%S") + " WIB"


def get_compact_timestamp() -> str:
    """Return compact timestamp for filenames (YYYYMMDD_HHMMSS)."""
    return datetime.datetime.now().strftime("%Y%m%d_%H%M%S")


_HISTORY_LOCK = threading.Lock()


def rotate_log_if_needed(
    file_path: str,
    max_bytes: int = DEFAULT_LOG_MAX_BYTES,
    archive_dir: Optional[str] = None,
) -> Optional[str]:
    """Rotate oversized log file into archive/ with timestamp suffix before appending."""
    if max_bytes <= 0 or not os.path.exists(file_path):
        return None
    try:
        if os.path.getsize(file_path) < max_bytes:
            return None
        target_archive = archive_dir or os.path.join(os.path.dirname(file_path), "archive")
        os.makedirs(target_archive, exist_ok=True)
        stem, ext = os.path.splitext(os.path.basename(file_path))
        stamp = get_compact_timestamp()
        dest = os.path.join(target_archive, f"{stem}_{stamp}{ext}")
        counter = 1
        while os.path.exists(dest):
            dest = os.path.join(target_archive, f"{stem}_{stamp}_{counter}{ext}")
            counter += 1
        os.replace(file_path, dest)
        return dest
    except Exception as exc:
        logger.debug(f"Log rotation skipped for {file_path}: {exc}")
        return None


def append_history_event(
    log_dir: str,
    event_type: str,
    summary: str,
    details: Optional[Dict[str, Any]] = None,
    host_name: Optional[str] = None,
    max_bytes: int = DEFAULT_LOG_MAX_BYTES,
) -> Dict[str, str]:
    """Append a structured lifecycle/trigger event to bco_history.jsonl and bco_history.log."""
    os.makedirs(log_dir, exist_ok=True)
    ts_wib = get_wib_timestamp_str()
    host = (host_name or socket.gethostname() or "UNKNOWN").strip()
    entry: Dict[str, Any] = {
        "timestamp_wib": ts_wib,
        "bco_version": BCO_VERSION,
        "host": host,
        "event_type": event_type,
        "summary": summary,
        "details": details or {},
    }
    jsonl_path = os.path.join(log_dir, "bco_history.jsonl")
    text_path = os.path.join(log_dir, "bco_history.log")
    details_compact = json.dumps(entry["details"], ensure_ascii=False)
    text_line = f"[{ts_wib}] [v{BCO_VERSION}] [{host}] [{event_type}] {summary} | details={details_compact}\n"
    json_line = json.dumps(entry, ensure_ascii=False) + "\n"

    with _HISTORY_LOCK:
        rotate_log_if_needed(jsonl_path, max_bytes=max_bytes)
        rotate_log_if_needed(text_path, max_bytes=max_bytes)
        with open(jsonl_path, "a", encoding="utf-8") as jf:
            jf.write(json_line)
            jf.flush()
        with open(text_path, "a", encoding="utf-8") as tf:
            tf.write(text_line)
            tf.flush()

    return {"jsonl_path": jsonl_path, "text_path": text_path}


def summarize_history(
    log_dir: str = r"C:\Contingency_Backup\Logs",
    recent_limit: int = 15,
) -> Dict[str, Any]:
    """Aggregate operational KPIs and recent events from persistent BCO history logs."""
    jsonl_path = os.path.join(log_dir, "bco_history.jsonl")
    events: List[Dict[str, Any]] = []
    if os.path.exists(jsonl_path):
        try:
            with open(jsonl_path, "r", encoding="utf-8-sig", errors="replace") as f:
                for raw in f:
                    line = raw.strip()
                    if not line:
                        continue
                    try:
                        parsed = json.loads(line)
                        if isinstance(parsed, dict):
                            events.append(parsed)
                    except Exception:
                        continue
        except Exception as exc:
            logger.debug(f"Could not read history ledger {jsonl_path}: {exc}")

    counts_by_type: Dict[str, int] = {}
    trigger_outcomes: Dict[str, int] = {}
    total_real_shutdowns = 0
    total_auto_cancelled = 0
    total_office_docs_saved = 0
    total_apps_mitigated = 0
    last_boot_autorun: Optional[Dict[str, Any]] = None
    last_trigger: Optional[Dict[str, Any]] = None

    for ev in events:
        etype = str(ev.get("event_type", "UNKNOWN"))
        counts_by_type[etype] = counts_by_type.get(etype, 0) + 1
        det = ev.get("details") if isinstance(ev.get("details"), dict) else {}

        if etype == "SYSTEM_BOOT_AUTORUN":
            last_boot_autorun = ev
        elif etype == "BCO_PROTOCOL_TRIGGERED":
            last_trigger = ev
            outcome = str(det.get("outcome", "UNKNOWN"))
            phase4_status = str(det.get("phase4_status", ""))
            label = f"{outcome} ({phase4_status})" if phase4_status else outcome
            trigger_outcomes[label] = trigger_outcomes.get(label, 0) + 1
            if phase4_status == "EXECUTING_SHUTDOWN":
                total_real_shutdowns += 1
            if outcome == "AUTO_CANCELLED_RECOVERED":
                total_auto_cancelled += 1
            try:
                total_office_docs_saved += int(det.get("office_saved", 0) or 0)
            except (TypeError, ValueError):
                pass
            try:
                total_apps_mitigated += int(det.get("apps_mitigated", 0) or 0)
            except (TypeError, ValueError):
                pass

    audit_files_count = 0
    if os.path.isdir(log_dir):
        try:
            audit_files_count = sum(
                1 for fn in os.listdir(log_dir)
                if fn.startswith("BCO_Audit_") and fn.endswith(".json")
            )
        except Exception:
            audit_files_count = 0

    limit = max(1, int(recent_limit))
    return {
        "bco_version": BCO_VERSION,
        "log_dir": log_dir,
        "jsonl_path": jsonl_path,
        "total_events": len(events),
        "counts_by_event_type": counts_by_type,
        "trigger_outcomes": trigger_outcomes,
        "total_boot_autoruns": counts_by_type.get("SYSTEM_BOOT_AUTORUN", 0),
        "total_manual_starts": counts_by_type.get("DAEMON_STARTED_MANUAL", 0),
        "total_rearms": counts_by_type.get("SENTRY_REARMED", 0),
        "total_manual_os_shutdowns": counts_by_type.get("MANUAL_OS_SHUTDOWN_DETECTED", 0),
        "total_sleep_suspends": counts_by_type.get("SYSTEM_SLEEP_SUSPEND", 0),
        "total_sleep_resumes": counts_by_type.get("SYSTEM_SLEEP_RESUME", 0),
        "total_triggers": counts_by_type.get("BCO_PROTOCOL_TRIGGERED", 0),
        "total_real_shutdowns": total_real_shutdowns,
        "total_auto_cancelled_recoveries": total_auto_cancelled,
        "total_office_docs_saved": total_office_docs_saved,
        "total_apps_mitigated": total_apps_mitigated,
        "audit_files_count": audit_files_count,
        "last_boot_autorun": last_boot_autorun,
        "last_trigger": last_trigger,
        "recent_events": events[-limit:],
    }


class AuditLogger:
    """
    Forensic timeline audit logger for Blackout Contingency Orchestrator.
    """
    def __init__(
        self,
        log_dir: str = r"C:\Contingency_Backup\Logs",
        dry_run: bool = True,
        max_log_bytes: int = DEFAULT_LOG_MAX_BYTES,
    ):
        self.log_dir = log_dir
        self.dry_run = dry_run
        self.max_log_bytes = max(0, int(max_log_bytes))
        self.session_id = f"BCO_{get_compact_timestamp()}"
        self.start_time = get_wib_timestamp_str()
        self.events: List[Dict[str, Any]] = []
        self.phase_results: Dict[str, Any] = {}
        
        if not os.path.exists(self.log_dir):
            os.makedirs(self.log_dir, exist_ok=True)

    def record_event(self, phase: str, event_name: str, details: Optional[Dict[str, Any]] = None):
        """Append an event to the chronological session timeline."""
        timestamp = get_wib_timestamp_str()
        entry = {
            "timestamp": timestamp,
            "phase": phase,
            "event": event_name,
            "details": details or {}
        }
        self.events.append(entry)
        logger.info(f"[{phase}] {event_name}: {details or ''}")

    def record_phase_result(self, phase_name: str, result_data: Dict[str, Any]):
        """Record the final outcome of an orchestration phase."""
        self.phase_results[phase_name] = result_data
        self.record_event(phase=phase_name, event_name="PHASE_COMPLETED", details=result_data)

    def save_report(self) -> str:
        """
        Serialize session timeline to JSON and append to master log.
        Returns the path of the generated JSON audit file.
        """
        report_data = {
            "bco_version": BCO_VERSION,
            "session_id": self.session_id,
            "start_time": self.start_time,
            "end_time": get_wib_timestamp_str(),
            "dry_run": self.dry_run,
            "total_events": len(self.events),
            "phase_results": self.phase_results,
            "timeline": self.events
        }

        # 1. Write structured JSON file
        json_filename = f"BCO_Audit_{get_compact_timestamp()}.json"
        json_path = os.path.join(self.log_dir, json_filename)
        try:
            with open(json_path, "w", encoding="utf-8") as f:
                json.dump(report_data, f, indent=2, ensure_ascii=False)
            logger.info(f"Audit report saved to: {json_path}")
        except Exception as e:
            logger.error(f"Failed to write JSON audit report: {e}")

        # 2. Append to human-readable master text log (with size rotation)
        master_log_path = os.path.join(self.log_dir, "bco_contingency.log")
        try:
            rotate_log_if_needed(master_log_path, max_bytes=self.max_log_bytes)
            with open(master_log_path, "a", encoding="utf-8") as f:
                f.write(f"\n==========================================================\n")
                f.write(f"BCO SESSION: {self.session_id} | VERSION: v{BCO_VERSION} | DRY_RUN: {self.dry_run}\n")
                f.write(f"Start: {self.start_time} | End: {report_data['end_time']}\n")
                f.write(f"----------------------------------------------------------\n")
                for ev in self.events:
                    f.write(f"[{ev['timestamp']}] [{ev['phase']}] {ev['event']}: {ev['details']}\n")
                f.write(f"==========================================================\n")
        except Exception as e:
            logger.error(f"Failed to append to master log: {e}")

        return json_path


if __name__ == "__main__":
    print("--- Running AuditLogger Test ---")
    auditor = AuditLogger(dry_run=True)
    auditor.record_event("INITIALIZATION", "SYSTEM_READY", {"status": "ACTIVE"})
    auditor.record_phase_result("PHASE_1_GUI", {"result": "TEST_PASSED"})
    saved_file = auditor.save_report()
    print(f"Report saved: {saved_file}")
