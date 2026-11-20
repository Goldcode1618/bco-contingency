"""
BCO Subsystem: Structured Audit Logger (audit_logger.py)
Records forensic timeline of blackout events, phase completions, and system actions.
Persists structured JSON reports and appended human-readable logs to C:\\Contingency_Backup\\Logs.
"""

import os
import sys
import json
import logging
import datetime
from typing import Dict, Any, List, Optional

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


class AuditLogger:
    """
    Forensic timeline audit logger for Blackout Contingency Orchestrator.
    """
    def __init__(self, log_dir: str = r"C:\Contingency_Backup\Logs", dry_run: bool = True):
        self.log_dir = log_dir
        self.dry_run = dry_run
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

        # 2. Append to human-readable master text log
        master_log_path = os.path.join(self.log_dir, "bco_contingency.log")
        try:
            with open(master_log_path, "a", encoding="utf-8") as f:
                f.write(f"\n==========================================================\n")
                f.write(f"BCO SESSION: {self.session_id} | DRY_RUN: {self.dry_run}\n")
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
