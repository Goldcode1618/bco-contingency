"""
BCO Subsystem: Active Time & Desktop/System Health Monitor (system_monitor.py)
Collects lightweight workstation telemetry (Active Time, CPU, RAM, Virtual Commit Sentinel,
Disk C: free space, OS Uptime, active Office apps) using psutil and native Win32 APIs.
Strictly zero subprocess calls (zero console window flashing).
"""

import os
import time
import ctypes
import datetime
from typing import Dict, Any, List, Tuple

import psutil

OFFICE_PROCESS_MAP = {
    "winword.exe": "Word",
    "excel.exe": "Excel",
    "powerpnt.exe": "PowerPoint",
}

COMMIT_WARNING_GB = 80.0
LOW_DISK_C_GB = 2.0


def format_duration_hms(seconds: float) -> str:
    """Formats seconds into HH:MM:SS."""
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def format_duration_id(seconds: float) -> str:
    """Formats seconds into concise Indonesian duration (e.g. '1h 02j 15m 08d' or '02j 15m 08d')."""
    total = max(0, int(seconds))
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    if days > 0:
        return f"{days}h {hours:02d}j {minutes:02d}m"
    return f"{hours:02d}j {minutes:02d}m {secs:02d}d"


class _PERFORMANCE_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_ulong),
        ("CommitTotal", ctypes.c_size_t),
        ("CommitLimit", ctypes.c_size_t),
        ("CommitPeak", ctypes.c_size_t),
        ("PhysicalTotal", ctypes.c_size_t),
        ("PhysicalAvailable", ctypes.c_size_t),
        ("SystemCache", ctypes.c_size_t),
        ("KernelTotal", ctypes.c_size_t),
        ("KernelPaged", ctypes.c_size_t),
        ("KernelNonpaged", ctypes.c_size_t),
        ("PageSize", ctypes.c_size_t),
        ("HandleCount", ctypes.c_ulong),
        ("ProcessCount", ctypes.c_ulong),
        ("ThreadCount", ctypes.c_ulong),
    ]


def get_virtual_commit_gb() -> Tuple[float, float]:
    """
    Returns (commit_used_gb, commit_limit_gb) using native Win32 GetPerformanceInfo
    with graceful fallback to psutil virtual+swap memory.
    """
    if os.name == "nt":
        try:
            pi = _PERFORMANCE_INFORMATION()
            pi.cb = ctypes.sizeof(pi)
            psapi = ctypes.windll.psapi
            if psapi.GetPerformanceInfo(ctypes.byref(pi), pi.cb):
                page_size = int(pi.PageSize) or 4096
                used_gb = round((int(pi.CommitTotal) * page_size) / (1024 ** 3), 2)
                limit_gb = round((int(pi.CommitLimit) * page_size) / (1024 ** 3), 2)
                return used_gb, limit_gb
        except Exception:
            pass

    vm = psutil.virtual_memory()
    sm = psutil.swap_memory()
    used_gb = round((vm.used + sm.used) / (1024 ** 3), 2)
    limit_gb = round((vm.total + sm.total) / (1024 ** 3), 2)
    return used_gb, limit_gb


def detect_open_office_apps() -> List[str]:
    """Quickly checks running process names for open Office apps without COM overhead."""
    found = set()
    try:
        for proc in psutil.process_iter(["name"]):
            name = (proc.info.get("name") or "").strip().lower()
            label = OFFICE_PROCESS_MAP.get(name)
            if label:
                found.add(label)
    except Exception:
        pass
    return sorted(found)


class SystemHealthMonitor:
    """
    Tracks daemon active time and workstation desktop/system health without spawning subprocesses.
    """

    def __init__(self, backup_drive: str = "C:\\"):
        self.backup_drive = backup_drive
        self.started_mono = time.perf_counter()
        self.started_epoch = time.time()
        self.started_at_wib = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S WIB")
        # Prime psutil non-blocking CPU delta
        try:
            psutil.cpu_percent(interval=None)
        except Exception:
            pass
        self._last_snapshot: Dict[str, Any] = {}
        self._last_sample_mono = 0.0

    def reset_start_time(self) -> None:
        self.started_mono = time.perf_counter()
        self.started_epoch = time.time()
        self.started_at_wib = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S WIB")

    def sample(self, min_interval_sec: float = 1.5) -> Dict[str, Any]:
        """
        Returns latest system health snapshot, throttling OS metric reads to min_interval_sec
        while always keeping active_time_sec fresh.
        """
        now_mono = time.perf_counter()
        active_sec = max(0.0, now_mono - self.started_mono)

        if self._last_snapshot and (now_mono - self._last_sample_mono) < min_interval_sec:
            snap = dict(self._last_snapshot)
            snap["active_time_sec"] = round(active_sec, 1)
            snap["active_time_hms"] = format_duration_hms(active_sec)
            snap["active_time_id"] = format_duration_id(active_sec)
            return snap

        try:
            cpu_pct = round(float(psutil.cpu_percent(interval=None)), 1)
        except Exception:
            cpu_pct = 0.0

        try:
            vm = psutil.virtual_memory()
            ram_used_gb = round(vm.used / (1024 ** 3), 2)
            ram_total_gb = round(vm.total / (1024 ** 3), 2)
            ram_pct = round(float(vm.percent), 1)
        except Exception:
            ram_used_gb, ram_total_gb, ram_pct = 0.0, 0.0, 0.0

        commit_used_gb, commit_limit_gb = get_virtual_commit_gb()
        commit_ok = commit_used_gb < COMMIT_WARNING_GB

        try:
            du = psutil.disk_usage(self.backup_drive)
            disk_free_gb = round(du.free / (1024 ** 3), 2)
            disk_pct = round(float(du.percent), 1)
        except Exception:
            disk_free_gb, disk_pct = 0.0, 0.0

        try:
            os_uptime_sec = max(0.0, time.time() - float(psutil.boot_time()))
        except Exception:
            os_uptime_sec = 0.0

        office_apps = detect_open_office_apps()

        # Desktop condition follows AM5 Workstation Sentinel rules:
        # Physical RAM up to 100% is normal; warn only on Virtual Commit >= 80 GB,
        # critically low backup disk C: (< 2 GB), or saturated CPU (>= 95%).
        flags = []
        if not commit_ok:
            flags.append("HIGH_COMMIT")
        if disk_free_gb > 0 and disk_free_gb < LOW_DISK_C_GB:
            flags.append("LOW_DISK_C")
        if cpu_pct >= 95.0:
            flags.append("HIGH_CPU")

        desktop_condition = "NORMAL" if not flags else "+".join(flags)

        snap = {
            "started_at_wib": self.started_at_wib,
            "started_epoch": round(self.started_epoch, 3),
            "active_time_sec": round(active_sec, 1),
            "active_time_hms": format_duration_hms(active_sec),
            "active_time_id": format_duration_id(active_sec),
            "desktop_condition": desktop_condition,
            "cpu_percent": cpu_pct,
            "ram_used_gb": ram_used_gb,
            "ram_total_gb": ram_total_gb,
            "ram_percent": ram_pct,
            "commit_used_gb": commit_used_gb,
            "commit_limit_gb": commit_limit_gb,
            "commit_sentinel_ok": commit_ok,
            "disk_c_free_gb": disk_free_gb,
            "disk_c_percent": disk_pct,
            "os_uptime_sec": round(os_uptime_sec, 1),
            "os_uptime_str": format_duration_id(os_uptime_sec),
            "office_apps_running": office_apps,
            "office_apps_count": len(office_apps),
            "summary_line": (
                f"{desktop_condition} | CPU {cpu_pct:.0f}% | "
                f"RAM {ram_used_gb:.1f}/{ram_total_gb:.0f}GB | "
                f"Commit {commit_used_gb:.1f}GB | C: {disk_free_gb:.0f}GB free"
            ),
        }

        self._last_snapshot = snap
        self._last_sample_mono = now_mono
        return dict(snap)
