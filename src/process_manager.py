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

VALID_BROWSER_CLOSE_MODES = ("terminate", "wm_close")

SYSTEM_ACCOUNT_MARKERS = (
    "nt authority\\system",
    "nt authority\\local service",
    "nt authority\\network service",
    "font driver host\\",
    "window manager\\",
)

DEFAULT_ENDTASK_TARGETS = {
    "chrome.exe",
    "chrome",
    "msedge.exe",
    "msedge",
    "brave.exe",
    "brave",
    "firefox.exe",
    "firefox",
    "opera.exe",
    "opera",
    "discord.exe",
    "discord",
    "discordsystemhelper.exe",
    "discordsystemhelper",
    "steam.exe",
    "steam",
    "steamwebhelper.exe",
    "steamwebhelper",
    "whatsapp.root.exe",
    "whatsapp.root",
    "telegram.exe",
    "telegram",
    "idman.exe",
    "idman",
    "teamviewer.exe",
    "teamviewer",
    "nvidia broadcast.exe",
    "nvidia broadcast",
    "wallpaper64.exe",
    "wallpaper64",
}

DEFAULT_BROWSER_TARGETS = {
    "chrome.exe",
    "chrome",
    "msedge.exe",
    "msedge",
    "brave.exe",
    "brave",
    "firefox.exe",
    "firefox",
    "opera.exe",
    "opera",
}

DEFAULT_RENDER_TARGETS = {
    "blender.exe",
    "blender",
    "resolve.exe",
    "resolve",
    "ffmpeg.exe",
    "ffmpeg",
    "handbrakecli.exe",
    "handbrakecli",
    "sldworks.exe",
    "sldworks",
    "afterfx.exe",
    "afterfx",
    "adobe premiere pro.exe",
    "adobe premiere pro",
    "obs64.exe",
    "obs64",
    "acad.exe",
    "acad",
}

DEFAULT_IMPORTANT_MONITORS = {
    "winword.exe",
    "winword",
    "excel.exe",
    "excel",
    "powerpnt.exe",
    "powerpnt",
    "code.exe",
    "code",
    "antigravity.exe",
    "antigravity",
    "antigravity ide.exe",
    "antigravity ide",
    "terminal64.exe",
    "terminal64",
    "discord.exe",
    "discord",
    "steam.exe",
    "steam",
} | DEFAULT_BROWSER_TARGETS | DEFAULT_RENDER_TARGETS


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
        with open(whitelist_path, "r", encoding="utf-8-sig") as f:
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


def _load_target_set(
    whitelist_path: str,
    json_key: str,
    default_set: Set[str],
) -> Set[str]:
    """Loads and normalizes a process target list from whitelist.json with safe defaults."""
    if not os.path.exists(whitelist_path):
        return set(default_set)
    try:
        with open(whitelist_path, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
        raw_targets = data.get(json_key)
        if not isinstance(raw_targets, list):
            return set(default_set)
        normalized = set()
        for entry in raw_targets:
            clean = str(entry).strip().lower()
            if not clean:
                continue
            normalized.add(clean)
            if clean.endswith(".exe"):
                normalized.add(clean[:-4])
        return normalized
    except Exception as e:
        logger.warning(f"Failed to load {json_key} ({e}); using defaults.")
        return set(default_set)


def load_endtask_targets(whitelist_path: str = r"C:\Antigravity\BCO-CONTINGENCY\config\whitelist.json") -> Set[str]:
    """Load and normalize mandatory end-task process names (e.g. browsers/tray apps) from config JSON."""
    return _load_target_set(whitelist_path, "endtask_targets", DEFAULT_ENDTASK_TARGETS)


def load_browser_targets(whitelist_path: str = r"C:\Antigravity\BCO-CONTINGENCY\config\whitelist.json") -> Set[str]:
    """Load and normalize browser process names that require WM_CLOSE grace for Restore Tabs."""
    return _load_target_set(whitelist_path, "browser_graceful_targets", DEFAULT_BROWSER_TARGETS)


def load_render_targets(whitelist_path: str = r"C:\Antigravity\BCO-CONTINGENCY\config\whitelist.json") -> Set[str]:
    """Load and normalize render/CAD/creative workload process names."""
    return _load_target_set(whitelist_path, "render_and_creative_targets", DEFAULT_RENDER_TARGETS)


def load_important_monitors(whitelist_path: str = r"C:\Antigravity\BCO-CONTINGENCY\config\whitelist.json") -> Set[str]:
    """Load and normalize important user/creative/browser apps tracked in Pre/Post-Boot snapshots."""
    return _load_target_set(whitelist_path, "important_app_monitors", DEFAULT_IMPORTANT_MONITORS)


def capture_important_apps_snapshot(
    whitelist_path: str = r"C:\Antigravity\BCO-CONTINGENCY\config\whitelist.json",
    redact_browser_titles: bool = False,
) -> Dict[str, Any]:
    """
    Captures a lightweight forensic snapshot of important active applications (Office, Browsers,
    IDEs, Render/CAD workloads, Discord/Steam) including process counts, RAM MB, and visible window titles.
    """
    monitors = load_important_monitors(whitelist_path)
    render_targets = load_render_targets(whitelist_path)
    browser_targets = load_browser_targets(whitelist_path)

    grouped: Dict[str, Dict[str, Any]] = {}
    seen_titles: Dict[str, set] = {}
    active_renders: List[str] = []
    active_browsers: List[str] = []

    for proc in psutil.process_iter(["pid", "name", "memory_info"]):
        try:
            pid = proc.info["pid"]
            name = proc.info.get("name") or ""
            if not name:
                continue
            name_lower = name.lower()
            name_no_ext = name_lower[:-4] if name_lower.endswith(".exe") else name_lower
            in_mon = (name_lower in monitors) or (name_no_ext in monitors)
            is_render = (name_lower in render_targets) or (name_no_ext in render_targets)
            is_browser = (name_lower in browser_targets) or (name_no_ext in browser_targets)
            if not (in_mon or is_render or is_browser):
                continue

            mem_info = proc.info.get("memory_info")
            rss_mb = round((mem_info.rss / (1024 * 1024)), 1) if mem_info else 0.0

            entry = grouped.setdefault(
                name,
                {
                    "name": name,
                    "process_count": 0,
                    "ram_mb": 0.0,
                    "category": "RENDER_CREATIVE" if is_render else ("BROWSER" if is_browser else "IMPORTANT"),
                    "window_count": 0,
                    "window_titles": [],
                    "titles_redacted": bool(is_browser and redact_browser_titles),
                },
            )
            title_set = seen_titles.setdefault(name, set())
            entry["process_count"] += 1
            entry["ram_mb"] = round(entry["ram_mb"] + rss_mb, 1)

            hwnds = get_hwnds_for_pid(pid)
            for hwnd in hwnds:
                title = (win32gui.GetWindowText(hwnd) or "").strip()
                if title and title not in title_set:
                    title_set.add(title)
                    entry["window_count"] = len(title_set)
                    if not (is_browser and redact_browser_titles) and len(entry["window_titles"]) < 5:
                        entry["window_titles"].append(title)

            if is_render and name not in active_renders:
                active_renders.append(name)
            if is_browser and name not in active_browsers:
                active_browsers.append(name)
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
        except Exception:
            continue

    apps_list = sorted(grouped.values(), key=lambda x: (-x["ram_mb"], x["name"].lower()))
    return {
        "captured_epoch": time.time(),
        "total_monitored_apps": len(apps_list),
        "total_monitored_processes": sum(a["process_count"] for a in apps_list),
        "active_render_workloads": sorted(active_renders),
        "active_browsers": sorted(active_browsers),
        "apps": apps_list,
    }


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
    grace_period_sec: float = 2.5,
    dry_run: bool = True
) -> List[Dict[str, Any]]:
    """
    Waits up to grace_period_sec for WM_CLOSE/pending targets to exit cleanly,
    calls proc.terminate() on any stubborn processes remaining, and (when grace_period_sec > 0)
    escalates to proc.kill() if any terminated process is still alive after 0.8s.
    """
    if not pending_targets:
        return []

    if dry_run:
        logger.info(
            f"[DRY_RUN] Would wait {grace_period_sec:.1f}s grace period for {len(pending_targets)} "
            "target process(es) before terminate()/kill() escalation."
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
                escalated.append(dict(target))
                logger.info(f"Grace period expired; terminated stubborn PID {pid} ('{name}')")
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        except Exception as e:
            logger.warning(f"Failed to terminate stubborn PID {pid} ('{name}'): {e}")

    if grace_period_sec > 0.0 and escalated:
        kill_deadline = time.perf_counter() + 0.8
        still_alive = list(escalated)
        while still_alive and time.perf_counter() < kill_deadline:
            still_alive = [t for t in still_alive if psutil.pid_exists(t["pid"])]
            if still_alive:
                time.sleep(0.2)
        for target in still_alive:
            pid = target["pid"]
            name = target["name"]
            try:
                proc = psutil.Process(pid)
                if proc.is_running():
                    proc.kill()
                    target["hard_killed"] = True
                    logger.warning(f"Hard-killed non-exiting PID {pid} ('{name}') via proc.kill().")
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
            except Exception as e:
                logger.warning(f"Failed to hard-kill PID {pid} ('{name}'): {e}")

    return escalated


def _terminate_browsers_direct(
    browser_targets_list: List[Dict[str, Any]],
    dry_run: bool = True,
) -> List[Dict[str, Any]]:
    """
    Directly terminates browser processes (root/windowed browser processes FIRST before
    renderer/helper children) with a short poll and proc.kill() escalation so Chromium/Firefox
    record an unclean exit (exit_type: 'Crashed') for instant 'Restore pages?' recovery.
    """
    if not browser_targets_list:
        return []

    ordered = sorted(
        browser_targets_list,
        key=lambda t: (0 if t.get("has_window") else 1, t["pid"]),
    )

    if dry_run:
        logger.info(
            f"[DRY_RUN] Would direct-terminate (End-Task) {len(ordered)} "
            "browser process(es) (root/windowed first) for fast Restore-Tabs recovery."
        )
        return []

    terminated: List[Dict[str, Any]] = []
    for target in ordered:
        pid = target["pid"]
        name = target["name"]
        try:
            proc = psutil.Process(pid)
            if proc.is_running():
                proc.terminate()
                terminated.append(dict(target))
                logger.info(
                    f"Direct End-Task (Restore-Tabs) -> PID {pid} "
                    f"('{name}', has_window={target.get('has_window')})"
                )
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        except Exception as e:
            logger.warning(f"Failed direct End-Task for PID {pid} ('{name}'): {e}")

    if terminated:
        kill_deadline = time.perf_counter() + 0.8
        still_alive = list(terminated)
        while still_alive and time.perf_counter() < kill_deadline:
            still_alive = [t for t in still_alive if psutil.pid_exists(t["pid"])]
            if still_alive:
                time.sleep(0.15)
        for target in still_alive:
            pid = target["pid"]
            name = target["name"]
            try:
                proc = psutil.Process(pid)
                if proc.is_running():
                    proc.kill()
                    target["hard_killed"] = True
                    logger.warning(f"Hard-killed non-exiting browser PID {pid} ('{name}') via proc.kill().")
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
            except Exception as e:
                logger.warning(f"Failed to hard-kill browser PID {pid} ('{name}'): {e}")

    return terminated


def mitigate_processes(
    whitelist_path: str = r"C:\Antigravity\BCO-CONTINGENCY\config\whitelist.json",
    dry_run: bool = True,
    grace_period_sec: float = 2.5,
    windowed_only: bool = True,
    browser_grace_sec: float = 4.0,
    render_grace_sec: float = 4.5,
    browser_close_mode: str = "terminate",
) -> Dict[str, Any]:
    """
    Inspect active processes, protect whitelisted and system-account applications,
    close browsers either via direct End-Task ('terminate', root/windowed first for instant
    Restore-Tabs crash recovery) or WM_CLOSE grace ('wm_close'), and apply extended grace for
    active render/CAD workloads before terminate/kill escalation.
    """
    mode = str(browser_close_mode or "terminate").strip().lower()
    if mode not in VALID_BROWSER_CLOSE_MODES:
        logger.warning(f"Invalid browser_close_mode '{browser_close_mode}'; falling back to 'terminate'.")
        mode = "terminate"

    whitelist = load_whitelist(whitelist_path)
    endtask_targets = load_endtask_targets(whitelist_path) - whitelist
    browser_targets = load_browser_targets(whitelist_path) - whitelist
    render_targets = load_render_targets(whitelist_path) - whitelist
    current_pid = os.getpid()

    # Also add parent PID (e.g. IDE / caller shell) to safety set
    try:
        parent_pid = psutil.Process(current_pid).ppid()
    except Exception:
        parent_pid = None

    summary: Dict[str, Any] = {
        "status": "COMPLETED",
        "dry_run": dry_run,
        "browser_close_mode": mode,
        "grace_period_sec": grace_period_sec,
        "effective_grace_sec": grace_period_sec,
        "protected_count": 0,
        "skipped_headless_count": 0,
        "mitigated_count": 0,
        "mandatory_endtask_count": 0,
        "browser_graceful_count": 0,
        "browser_terminated_count": 0,
        "active_render_detected": [],
        "escalated_terminated_count": 0,
        "remaining_endtask_count": 0,
        "remaining_endtask_pids": [],
        "protected_samples": [],
        "mitigated_processes": [],
        "escalated_processes": []
    }

    logger.info(
        f"Scanning system processes (dry_run={dry_run}, windowed_only={windowed_only}, "
        f"browser_close_mode={mode})..."
    )
    pending_grace: List[Dict[str, Any]] = []
    browser_direct_endtask: List[Dict[str, Any]] = []
    has_windowed_browser = False
    has_windowed_render = False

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

            is_browser = (name_lower in browser_targets) or (name_no_ext in browser_targets)
            is_render = (name_lower in render_targets) or (name_no_ext in render_targets)
            is_endtask = (name_lower in endtask_targets) or (name_no_ext in endtask_targets) or is_browser
            if is_render and name not in summary["active_render_detected"]:
                summary["active_render_detected"].append(name)

            hwnds = get_hwnds_for_pid(pid)
            if is_browser and mode == "terminate":
                entry = {
                    "pid": pid,
                    "name": name,
                    "stage": "BROWSER_DIRECT_ENDTASK",
                    "mandatory_endtask": True,
                    "is_browser": True,
                    "is_render": is_render,
                    "has_window": bool(hwnds),
                }
                summary["mitigated_count"] += 1
                summary["mandatory_endtask_count"] += 1
                summary["browser_terminated_count"] += 1
                summary["mitigated_processes"].append(entry)
                browser_direct_endtask.append(entry)
                if dry_run:
                    logger.info(
                        f"[DRY_RUN] Simulated direct End-Task (Restore-Tabs) -> PID {pid} "
                        f"('{name}', has_window={bool(hwnds)})"
                    )
                continue

            if hwnds:
                entry = {
                    "pid": pid,
                    "name": name,
                    "stage": "WM_CLOSE",
                    "mandatory_endtask": is_endtask,
                    "is_browser": is_browser,
                    "is_render": is_render,
                }
                summary["mitigated_count"] += 1
                if is_endtask:
                    summary["mandatory_endtask_count"] += 1
                if is_browser:
                    summary["browser_graceful_count"] += 1
                    has_windowed_browser = True
                if is_render:
                    has_windowed_render = True
                summary["mitigated_processes"].append(entry)
                send_graceful_close(pid, name, dry_run=dry_run, hwnds=hwnds)
                pending_grace.append(entry)
            elif is_endtask:
                entry = {
                    "pid": pid,
                    "name": name,
                    "stage": "MANDATORY_ENDTASK",
                    "mandatory_endtask": True,
                    "is_browser": is_browser,
                    "is_render": is_render,
                }
                summary["mitigated_count"] += 1
                summary["mandatory_endtask_count"] += 1
                summary["mitigated_processes"].append(entry)
                if dry_run:
                    logger.info(f"[DRY_RUN] Simulated mandatory end-task -> PID {pid} ('{name}')")
                else:
                    logger.info(f"Queued mandatory end-task -> PID {pid} ('{name}')")
                pending_grace.append(entry)
            elif not windowed_only:
                entry = {"pid": pid, "name": name, "stage": "TERMINATE", "mandatory_endtask": False}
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

    browser_terminated = _terminate_browsers_direct(
        browser_direct_endtask,
        dry_run=dry_run,
    )

    effective_grace = grace_period_sec
    if grace_period_sec > 0.0:
        if has_windowed_browser:
            effective_grace = max(effective_grace, float(browser_grace_sec))
        if has_windowed_render:
            effective_grace = max(effective_grace, float(render_grace_sec))
    summary["effective_grace_sec"] = effective_grace

    escalated = _wait_and_terminate_stubborn(
        pending_grace,
        grace_period_sec=effective_grace,
        dry_run=dry_run
    )
    all_terminated = browser_terminated + escalated
    summary["escalated_terminated_count"] = len(all_terminated)
    summary["escalated_processes"] = all_terminated

    if not dry_run:
        seen_remaining: Set[int] = set()
        remaining_pids: List[int] = []
        for t in pending_grace + browser_direct_endtask:
            pid = t["pid"]
            if pid not in seen_remaining and t.get("mandatory_endtask") and psutil.pid_exists(pid):
                seen_remaining.add(pid)
                remaining_pids.append(pid)
        summary["remaining_endtask_pids"] = remaining_pids
        summary["remaining_endtask_count"] = len(remaining_pids)

    logger.info(
        f"Process scan complete. Protected: {summary['protected_count']}, "
        f"Mitigated: {summary['mitigated_count']} (MandatoryEndTask: {summary['mandatory_endtask_count']}, "
        f"BrowserMode: {mode}, BrowserDirectEndTask: {summary['browser_terminated_count']}), "
        f"Skipped Headless Helpers: {summary['skipped_headless_count']}, "
        f"Escalated Terminated: {summary['escalated_terminated_count']}, "
        f"Remaining EndTask: {summary['remaining_endtask_count']}"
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
