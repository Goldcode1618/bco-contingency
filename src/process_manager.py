"""
BCO Subsystem: Process Management Engine (process_manager.py)
Graceful mitigation of non-essential processes with strict whitelist protection.
Guarantees zero interference with OS kernel, trading terminals, and monitoring daemons.
"""

import os
import sys
import time
import json
import logging
from typing import Dict, Any, List, Set, Optional

import psutil
import win32gui
import win32con
import win32process

logger = logging.getLogger("BCO.ProcessManager")
if not logger.handlers:
    logging.basicConfig(level=logging.INFO, format="[%(asctime)s] [%(levelname)s] %(message)s")

SYSTEM_ACCOUNT_MARKERS = (
    "nt authority\\system",
    "nt authority\\local service",
    "nt authority\\network service",
    "font driver host\\",
    "window manager\\",
)


def is_system_account(username: Optional[str]) -> bool:
    """Returns True if the process runs under a protected Windows system/service account."""
    if not username:
        return True
    norm = str(username).strip().lower()
    return any(norm.startswith(marker) for marker in SYSTEM_ACCOUNT_MARKERS)


def load_whitelist(whitelist_path: str = r"C:\Antigravity\BCO-CONTINGENCY\config\whitelist.json") -> Set[str]:
    """Load and normalize protected processes from JSON (including all categories)."""
    if not os.path.exists(whitelist_path):
        logger.error(f"Whitelist configuration not found at: {whitelist_path}")
        return set()

    try:
        with open(whitelist_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            
        raw_list = list(data.get("protected_processes", []))
        categories = data.get("categories", {})
        for cat_name, cat_procs in categories.items():
            if isinstance(cat_procs, list):
                raw_list.extend(cat_procs)

        normalized = set()
        for p in raw_list:
            clean = p.strip().lower()
            normalized.add(clean)
            if clean.endswith(".exe"):
                normalized.add(clean[:-4])
                
        logger.info(f"Loaded {len(normalized)} normalized protected process identifiers.")
        return normalized
    except Exception as e:
        logger.error(f"Failed to load whitelist: {e}")
        return set()


def get_hwnds_for_pid(pid: int) -> List[int]:
    """Find all top-level window handles associated with a given process ID."""
    hwnds = []

    def enum_windows_callback(hwnd, extra):
        if win32gui.IsWindowVisible(hwnd):
            _, win_pid = win32process.GetWindowThreadProcessId(hwnd)
            if win_pid == pid:
                hwnds.append(hwnd)
        return True

    try:
        win32gui.EnumWindows(enum_windows_callback, None)
    except Exception as e:
        logger.debug(f"EnumWindows error for PID {pid}: {e}")
    return hwnds


def send_graceful_close(pid: int, proc_name: str, dry_run: bool = True, hwnds: Optional[List[int]] = None) -> bool:
    """
    Attempt to close process gracefully via WM_CLOSE to top-level window handles.
    Returns True if WM_CLOSE was dispatched (or simulated) to at least one window.
    """
    target_hwnds = hwnds if hwnds is not None else get_hwnds_for_pid(pid)

    if not target_hwnds:
        return False

    for hwnd in target_hwnds:
        title = win32gui.GetWindowText(hwnd)
        if dry_run:
            logger.info(f"[DRY_RUN] Simulated WM_CLOSE -> PID {pid} ('{proc_name}', Window: '{title}')")
        else:
            try:
                win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
                logger.info(f"Sent WM_CLOSE -> PID {pid} ('{proc_name}', Window: '{title}')")
            except Exception as e:
                logger.warning(f"Failed to send WM_CLOSE to PID {pid}: {e}")
    return True


def _wait_and_terminate_stubborn(
    pending_targets: List[Dict[str, Any]],
    grace_period_sec: float = 2.0,
    dry_run: bool = True
) -> List[Dict[str, Any]]:
    """
    Waits up to grace_period_sec for WM_CLOSE targets to exit cleanly,
    then calls proc.terminate() on any stubborn processes remaining.
    """
    if not pending_targets:
        return []

    if dry_run:
        logger.info(
            f"[DRY_RUN] Would wait {grace_period_sec:.1f}s grace period for {len(pending_targets)} "
            "windowed app(s) before terminate() escalation."
        )
        return []

    deadline = time.perf_counter() + max(0.0, grace_period_sec)
    remaining = list(pending_targets)
    while remaining and time.perf_counter() < deadline:
        remaining = [t for t in remaining if psutil.pid_exists(t["pid"])]
        if remaining:
            time.sleep(0.2)

    escalated: List[Dict[str, Any]] = []
    for target in remaining:
        pid = target["pid"]
        name = target["name"]
        try:
            proc = psutil.Process(pid)
            if proc.is_running():
                proc.terminate()
                escalated.append(target)
                logger.info(f"Grace period expired; terminated stubborn PID {pid} ('{name}')")
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        except Exception as e:
            logger.warning(f"Failed to terminate stubborn PID {pid} ('{name}'): {e}")
    return escalated


def mitigate_processes(
    whitelist_path: str = r"C:\Antigravity\BCO-CONTINGENCY\config\whitelist.json",
    dry_run: bool = True,
    grace_period_sec: float = 2.0,
    windowed_only: bool = True
) -> Dict[str, Any]:
    """
    Inspect active processes, protect whitelisted and system-account applications,
    and run Two-Stage Graceful termination (WM_CLOSE -> grace_period_sec -> terminate)
    on non-whitelisted user-session applications.
    """
    whitelist = load_whitelist(whitelist_path)
    current_pid = os.getpid()

    # Also add parent PID (e.g. IDE / caller shell) to safety set
    try:
        parent_pid = psutil.Process(current_pid).ppid()
    except Exception:
        parent_pid = None

    summary: Dict[str, Any] = {
        "status": "COMPLETED",
        "dry_run": dry_run,
        "grace_period_sec": grace_period_sec,
        "protected_count": 0,
        "skipped_headless_count": 0,
        "mitigated_count": 0,
        "escalated_terminated_count": 0,
        "protected_samples": [],
        "mitigated_processes": [],
        "escalated_processes": []
    }

    logger.info(f"Scanning system processes (dry_run={dry_run}, windowed_only={windowed_only})...")
    pending_grace: List[Dict[str, Any]] = []

    for proc in psutil.process_iter(['pid', 'name', 'username']):
        try:
            pid = proc.info['pid']
            name = proc.info['name']
            username = proc.info.get('username')

            if not name:
                continue

            # Protect OS idle/system PIDs, orchestrator process, and its direct parent
            if pid in (0, 4, current_pid, parent_pid):
                summary["protected_count"] += 1
                continue

            name_lower = name.lower()
            name_no_ext = name_lower[:-4] if name_lower.endswith(".exe") else name_lower

            # Check whitelist membership or Windows system/service accounts
            if name_lower in whitelist or name_no_ext in whitelist or is_system_account(username):
                summary["protected_count"] += 1
                if len(summary["protected_samples"]) < 10:
                    summary["protected_samples"].append(f"{name} (PID {pid})")
                continue

            hwnds = get_hwnds_for_pid(pid)
            if hwnds:
                entry = {"pid": pid, "name": name, "stage": "WM_CLOSE"}
                summary["mitigated_count"] += 1
                summary["mitigated_processes"].append(entry)
                send_graceful_close(pid, name, dry_run=dry_run, hwnds=hwnds)
                pending_grace.append(entry)
            elif not windowed_only:
                entry = {"pid": pid, "name": name, "stage": "TERMINATE"}
                summary["mitigated_count"] += 1
                summary["mitigated_processes"].append(entry)
                if dry_run:
                    logger.info(f"[DRY_RUN] Simulated proc.terminate() -> PID {pid} ('{name}')")
                else:
                    proc.terminate()
                    logger.info(f"Sent terminate() -> PID {pid} ('{name}')")
            else:
                summary["skipped_headless_count"] += 1

        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
        except Exception as e:
            logger.debug(f"Error inspecting process: {e}")

    escalated = _wait_and_terminate_stubborn(
        pending_grace,
        grace_period_sec=grace_period_sec,
        dry_run=dry_run
    )
    summary["escalated_terminated_count"] = len(escalated)
    summary["escalated_processes"] = escalated

    logger.info(
        f"Process scan complete. Protected: {summary['protected_count']}, "
        f"Mitigated (Windowed): {summary['mitigated_count']}, "
        f"Skipped Headless Helpers: {summary['skipped_headless_count']}, "
        f"Escalated Terminated: {summary['escalated_terminated_count']}"
    )
    return summary


if __name__ == "__main__":
    is_dry = "--execute" not in sys.argv
    print(f"--- Running Process Manager Test (dry_run={is_dry}) ---")
    res = mitigate_processes(dry_run=is_dry)
    print(f"Protected count: {res['protected_count']}")
    print(f"Mitigated count: {res['mitigated_count']}")
    if res['mitigated_processes']:
        print("Sample mitigated (first 5):", res['mitigated_processes'][:5])
