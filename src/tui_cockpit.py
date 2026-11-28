"""
BCO 4-Window Telemetry Cockpit (tui_cockpit.py)
Interactive 4-Quadrant 2x2 Grid Cockpit TUI for Blackout Contingency Orchestrator.
Inspired by Ares Trading AI quadrant telemetry architecture.
"""

import os
import sys
import time
import json
import socket
import threading
import shutil
import subprocess
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, Optional, Tuple, List

try:
    import msvcrt
    MSVCRT_AVAILABLE = True
except ImportError:
    MSVCRT_AVAILABLE = False

import ctypes
from ctypes import wintypes

from rich.console import Console, Group
from rich.table import Table
from rich.text import Text
from rich.live import Live
from rich.layout import Layout
from rich.panel import Panel
from rich import box

try:
    from version import BCO_VERSION
except ImportError:
    BCO_VERSION = "1.1.0"

# Ensure UTF-8 output on Windows terminal
try:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# Workstation AM5 configuration defaults
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(ROOT_DIR, "config", "orchestrator_config.json")
CONFIG_LOCAL_PATH = os.path.join(ROOT_DIR, "config", "orchestrator_config.local.json")
WHITELIST_PATH = os.path.join(ROOT_DIR, "config", "whitelist.json")
BACKUP_DIR = "C:\\Contingency_Backup"
LOG_DIR = os.path.join(BACKUP_DIR, "Logs")
os.makedirs(LOG_DIR, exist_ok=True)
LIVE_STATE_FILE = os.path.join(LOG_DIR, "bco_live_state.json")
STOP_FLAG_FILE = os.path.join(LOG_DIR, "bco_stop.flag")
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0
_sim_process: Optional[subprocess.Popen] = None


def is_daemon_ipc_fresh(max_age_sec: float = 2.5) -> bool:
    """Returns True if bco_daemon.py is actively publishing fresh IPC snapshots."""
    try:
        if not os.path.exists(LIVE_STATE_FILE):
            return False
        with open(LIVE_STATE_FILE, "r", encoding="utf-8-sig") as f:
            snap = json.load(f)
        age = time.time() - float(snap.get("timestamp_epoch", 0))
        return 0.0 <= age <= max_age_sec
    except Exception:
        return False


def load_whitelist_summary() -> Tuple[int, str]:
    """Reads dynamic count and sample names from whitelist.json."""
    try:
        if os.path.exists(WHITELIST_PATH):
            with open(WHITELIST_PATH, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
            names = set(data.get("protected_processes", []))
            for cat_list in data.get("categories", {}).values():
                if isinstance(cat_list, list):
                    names.update(cat_list)
            highlights = [n for n in ("Antigravity.exe", "node.exe", "terminal64.exe", "WindowsTerminal.exe", "python.exe") if n in names]
            sample_str = ", ".join(highlights[:4]) if highlights else "OS & Drivers"
            return len(names), f"{len(names)} Protected ({sample_str}, ...)"
    except Exception:
        pass
    return 0, "Whitelist active"


def _is_valid_ipv4(ip: str) -> bool:
    parts = ip.split(".")
    if len(parts) != 4:
        return False
    try:
        socket.inet_aton(ip)
        return ip != "0.0.0.0"
    except OSError:
        return False


def discover_default_gateway(fallback: str = "192.168.1.1") -> str:
    """Discovers the active default gateway IP using Windows routing table without creating a console window."""
    try:
        out = subprocess.check_output(
            ["route", "print", "0.0.0.0"],
            text=True,
            errors="replace",
            timeout=2,
            creationflags=CREATE_NO_WINDOW,
        )
        candidates = []
        in_active_routes = False
        for line in out.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.lower().startswith("persistent routes"):
                break
            if stripped.startswith("====") and in_active_routes:
                break
            parts = stripped.split()
            if len(parts) >= 5 and parts[0] == "0.0.0.0" and parts[1] == "0.0.0.0":
                in_active_routes = True
                gw = parts[2]
                iface = parts[3]
                if _is_valid_ipv4(gw) and _is_valid_ipv4(iface):
                    try:
                        metric = int(parts[4])
                    except ValueError:
                        metric = 999999
                    candidates.append((metric, gw))
        if candidates:
            candidates.sort(key=lambda item: item[0])
            return candidates[0][1]
        for line in out.splitlines():
            c = line.strip()
            if _is_valid_ipv4(c):
                return c
    except Exception:
        pass
    return fallback


def discover_local_ip(fallback: str = "127.0.0.1") -> str:
    """Discovers the active local LAN IPv4 address without sending network traffic."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.168.1.1", 80))
        return s.getsockname()[0]
    except Exception:
        return fallback
    finally:
        s.close()


def discover_wifi_ssid(fallback: str = "Wi-Fi") -> str:
    """Discovers the currently connected Windows Wi-Fi SSID."""
    try:
        out = subprocess.check_output(
            ["netsh", "wlan", "show", "interfaces"],
            text=True,
            timeout=2,
            creationflags=CREATE_NO_WINDOW,
        )
        for line in out.splitlines():
            stripped = line.strip()
            if stripped.startswith("SSID") and not stripped.startswith("BSSID"):
                parts = stripped.split(":", 1)
                if len(parts) == 2 and parts[1].strip():
                    return parts[1].strip()
    except Exception:
        pass
    return fallback


def load_config() -> Dict[str, Any]:
    default_cfg = {
        "dry_run": True,
        "udp_port": 50505,
        "gateway_ip": "auto",
        "heartbeat_timeout_ms": 750,
        "startup_grace_seconds": 15,
        "countdown_seconds": 10,
        "backup_dir": BACKUP_DIR
    }
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
                default_cfg.update(data)
        except Exception:
            pass
    if os.path.exists(CONFIG_LOCAL_PATH):
        try:
            with open(CONFIG_LOCAL_PATH, "r", encoding="utf-8-sig") as f:
                local_data = json.load(f)
            if isinstance(local_data, dict):
                default_cfg.update({k: v for k, v in local_data.items() if not str(k).startswith("_")})
        except Exception:
            pass
    raw_gw = str(default_cfg.get("gateway_ip", "auto")).strip()
    if raw_gw.lower() in ("", "auto"):
        default_cfg["gateway_ip"] = discover_default_gateway()
    return default_cfg


# Global Runtime State
class CockpitState:
    def __init__(self):
        self.lock = threading.Lock()
        self.running = True
        self.cfg = load_config()
        
        # Sentry Telemetry
        self.sentry_connected = False
        self.sentry_ip = "Waiting..."
        self.sentry_mac = "ESP32-C3"
        self.v_sense = 0.000
        self.raw_adc = 0
        self.rssi = -99
        self.seq = 0
        self.grid_state = 1  # 1 = Healthy, 0 = Fail
        self.last_heartbeat_time = 0.0
        self.heartbeat_hz = 0.0
        self.packet_count = 0
        self.status_str = "WAITING"
        
        # Network & Gateway
        self.host_ip = discover_local_ip()
        self.wifi_ssid = discover_wifi_ssid()
        self.gateway_ip = self.cfg.get("gateway_ip", "192.168.1.1")
        self.gateway_online = True
        self.gateway_latency_ms = 0.0
        self.last_gateway_check = 0.0
        
        # Decision Paths
        self.path_a_armed = True
        self.path_b_armed = True
        self.path_c_armed = True
        self.contingency_state = "IDLE / ARMED"  # IDLE / ARMED, PRE_ALERT, TRIGGERED, CANCELLED
        self.countdown_remaining = 10
        self.dry_run = self.cfg.get("dry_run", True)
        self.enable_os_shutdown = bool(self.cfg.get("enable_os_shutdown", False))
        
        # Office Interop
        self.word_docs: List[str] = []
        self.excel_docs: List[str] = []
        self.ppt_docs: List[str] = []
        self.last_office_check = 0.0
        
        # Protected Processes & Targets
        self.protected_count = 14
        self.target_mitigation_count = 0
        
        # Event stream (last 6 events)
        self.events: List[Tuple[str, str, str]] = [
            (datetime.now().strftime("%H:%M:%S"), "INFO", "BCO 4-Window Telemetry Cockpit initialized."),
            (datetime.now().strftime("%H:%M:%S"), "INFO", f"Listening on UDP port {self.cfg.get('udp_port', 50505)}.")
        ]

    def add_event(self, level: str, msg: str):
        with self.lock:
            ts = datetime.now().strftime("%H:%M:%S")
            self.events.append((ts, level, msg))
            if len(self.events) > 8:
                self.events.pop(0)

    def to_dict(self) -> Dict[str, Any]:
        with self.lock:
            return {
                "sentry_connected": self.sentry_connected,
                "sentry_ip": self.sentry_ip,
                "v_sense": self.v_sense,
                "rssi": self.rssi,
                "seq": self.seq,
                "grid_state": self.grid_state,
                "status": self.status_str,
                "gateway_online": self.gateway_online,
                "gateway_latency_ms": self.gateway_latency_ms,
                "contingency_state": self.contingency_state,
                "dry_run": self.dry_run,
                "enable_os_shutdown": self.enable_os_shutdown,
                "countdown_remaining": self.countdown_remaining
            }


state = CockpitState()


# =========================================================================
# BACKGROUND WORKERS: UDP TELEMETRY & NETWORK WATCHER
# =========================================================================

def udp_listener_worker():
    """
    Standalone UDP listener for ESP32-C3 datagrams on port 50505.
    Automatically yields UDP port 50505 whenever bco_daemon.py IPC is active
    to prevent Windows dual-socket packet contention.
    """
    port = state.cfg.get("udp_port", 50505)
    # Give bco_daemon IPC a brief window if both are launched simultaneously
    time.sleep(0.4)
    sock: Optional[socket.socket] = None
    last_calc_time = time.perf_counter()
    packets_in_sec = 0

    try:
        while state.running:
            daemon_active = is_daemon_ipc_fresh()
            if daemon_active:
                if sock is not None:
                    try:
                        sock.close()
                    except Exception:
                        pass
                    sock = None
                    state.add_event("INFO", "Detected active bco_daemon IPC; yielded UDP 50505 to daemon.")
                time.sleep(0.5)
                continue

            if sock is None:
                try:
                    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    sock.bind(("0.0.0.0", port))
                    sock.settimeout(0.5)
                except Exception as e:
                    state.add_event("WARN", f"UDP Bind Warning: {e}")
                    if sock is not None:
                        try:
                            sock.close()
                        except Exception:
                            pass
                        sock = None
                    time.sleep(1.0)
                    continue

            try:
                data, addr = sock.recvfrom(2048)
                now = time.perf_counter()
                packets_in_sec += 1
                if now - last_calc_time >= 1.0:
                    state.heartbeat_hz = packets_in_sec / (now - last_calc_time)
                    packets_in_sec = 0
                    last_calc_time = now

                text = data.decode("utf-8", errors="replace")
                parsed = json.loads(text)
                if isinstance(parsed, dict):
                    with state.lock:
                        state.sentry_connected = True
                        state.sentry_ip = addr[0]
                        state.v_sense = float(parsed.get("v_sense", 3.214))
                        state.raw_adc = int((state.v_sense / 3.3) * 4095)
                        state.rssi = int(parsed.get("rssi", -45))
                        state.seq = int(parsed.get("seq", state.seq + 1))
                        state.grid_state = int(parsed.get("grid_state", 1))
                        state.last_heartbeat_time = now
                        state.packet_count += 1

                        status_text = str(parsed.get("status", "")).upper()
                        if status_text == "MAINS_FAIL" or state.grid_state == 0:
                            state.grid_state = 0
                            state.status_str = "MAINS_FAIL"
                            state.contingency_state = "PRE_ALERT (COUNTDOWN)"
                            state.add_event("CRIT", f"FAST-PATH MAINS_FAIL burst from {addr[0]}! V: {state.v_sense:.3f}V")
                        else:
                            state.status_str = "HEALTHY"
                            if state.contingency_state.startswith("PRE_ALERT"):
                                state.contingency_state = "IDLE / ARMED"
                                state.add_event("INFO", f"AC Mains restored from {addr[0]} (V: {state.v_sense:.3f}V).")
            except socket.timeout:
                pass
            except Exception:
                pass
    finally:
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass


def live_state_sync_worker():
    """Syncs live telemetry and orchestrator state from bco_daemon's bco_live_state.json."""
    last_seq_seen = -1
    hz_window_start = time.perf_counter()
    hz_packets = 0
    while state.running:
        try:
            if os.path.exists(LIVE_STATE_FILE):
                with open(LIVE_STATE_FILE, "r", encoding="utf-8-sig") as f:
                    snap = json.load(f)
                age = time.time() - float(snap.get("timestamp_epoch", 0))
                now = time.perf_counter()
                if age < 2.5:
                    with state.lock:
                        state.sentry_connected = bool(snap.get("sentry_connected", False))
                        state.sentry_ip = str(snap.get("sentry_ip", state.sentry_ip))
                        state.v_sense = float(snap.get("v_sense", state.v_sense))
                        state.raw_adc = int(snap.get("raw_adc", state.raw_adc))
                        state.rssi = int(snap.get("rssi", state.rssi))
                        seq_val = int(snap.get("seq", state.seq))
                        if seq_val != last_seq_seen and state.sentry_connected:
                            state.packet_count += 1
                            hz_packets += 1
                            last_seq_seen = seq_val
                        if now - hz_window_start >= 1.0:
                            state.heartbeat_hz = hz_packets / (now - hz_window_start)
                            hz_packets = 0
                            hz_window_start = now
                        state.seq = seq_val
                        state.grid_state = int(snap.get("grid_state", 1))
                        state.status_str = str(snap.get("status", "HEALTHY"))
                        hb_age = snap.get("heartbeat_age_sec", None)
                        if hb_age is not None and float(hb_age) >= 0.0:
                            state.last_heartbeat_time = now - float(hb_age)
                        elif state.sentry_connected and seq_val != last_seq_seen:
                            state.last_heartbeat_time = now
                        state.gateway_online = bool(snap.get("gateway_online", state.gateway_online))
                        state.gateway_ip = str(snap.get("gateway_ip", state.gateway_ip))
                        state.contingency_state = str(snap.get("contingency_state", state.contingency_state))
                        state.dry_run = bool(snap.get("dry_run", state.dry_run))
                        state.enable_os_shutdown = bool(snap.get("enable_os_shutdown", state.enable_os_shutdown))
        except Exception:
            pass
        time.sleep(0.25)


def gateway_watcher_worker():
    """Periodically checks gateway reachability via TCP probe with ICMP ping fallback."""
    gw_ip = state.gateway_ip
    while state.running:
        now = time.perf_counter()
        if now - state.last_gateway_check >= 1.0:
            state.last_gateway_check = now
            t0 = time.perf_counter()
            online = False
            latency = 0.0
            for test_port in (80, 53, 443):
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(0.2)
                try:
                    res = s.connect_ex((gw_ip, test_port))
                    if res == 0:
                        online = True
                        latency = max(0.5, (time.perf_counter() - t0) * 1000)
                        break
                except Exception:
                    pass
                finally:
                    s.close()

            if not online:
                try:
                    res = subprocess.run(
                        ["ping", "-n", "1", "-w", "200", gw_ip],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=CREATE_NO_WINDOW,
                    )
                    online = (res.returncode == 0)
                    latency = max(0.5, (time.perf_counter() - t0) * 1000) if online else 0.0
                except Exception:
                    online = False

            with state.lock:
                state.gateway_online = online
                state.gateway_latency_ms = round(latency, 1)
        time.sleep(0.5)


def office_interop_worker():
    """Asynchronously polls open Word, Excel, and PowerPoint documents."""
    while state.running:
        now = time.perf_counter()
        if now - state.last_office_check >= 3.0:
            state.last_office_check = now
            w_list, x_list, p_list = [], [], []
            try:
                import pythoncom
                import win32com.client
                pythoncom.CoInitialize()
                try:
                    w = win32com.client.GetActiveObject("Word.Application")
                    for i in range(1, w.Documents.Count + 1):
                        d = w.Documents.Item(i)
                        w_list.append(f"{d.Name} ({'Saved' if d.Saved else 'Unsaved'})")
                except Exception:
                    pass
                try:
                    x = win32com.client.GetActiveObject("Excel.Application")
                    for i in range(1, x.Workbooks.Count + 1):
                        b = x.Workbooks.Item(i)
                        x_list.append(f"{b.Name} ({'Saved' if b.Saved else 'Unsaved'})")
                except Exception:
                    pass
                try:
                    p = win32com.client.GetActiveObject("PowerPoint.Application")
                    for i in range(1, p.Presentations.Count + 1):
                        pr = p.Presentations.Item(i)
                        p_list.append(f"{pr.Name} ({'Saved' if pr.Saved else 'Unsaved'})")
                except Exception:
                    pass
                pythoncom.CoUninitialize()
            except Exception:
                pass

            with state.lock:
                state.word_docs = w_list
                state.excel_docs = x_list
                state.ppt_docs = p_list
        time.sleep(1.0)


# =========================================================================
# QUADRANT PANE BUILDERS (ARES TUI 2x2 ARCHITECTURE)
# =========================================================================

def build_top_left_pane() -> Panel:
    """QUADRANT 1: Sentry Hardware & Pre-Diode ADC Telemetry."""
    now = time.perf_counter()
    elapsed_hb = now - state.last_heartbeat_time if state.last_heartbeat_time > 0 else 999.0
    connected = elapsed_hb < 2.0 and state.sentry_connected

    status_tag = "[bold green]● GRID HEALTHY[/]" if state.grid_state == 1 else "[bold red blink]▲ MAINS FAIL[/]"
    conn_tag = "[bold green]CONNECTED[/]" if connected else "[bold red]DROPOUT[/]"

    table = Table(box=box.SIMPLE, show_header=False, expand=True, padding=(0, 1))
    table.add_column("Key", style="bold cyan", width=18)
    table.add_column("Val", style="bold white")

    table.add_row("Sentry Node", f"ESP32-C3 SuperMini (v1.2) [{conn_tag}]")
    table.add_row("Node IP & MAC", f"{state.sentry_ip} (Port 50505) | {state.sentry_mac}")

    # RSSI bar
    rssi = state.rssi
    rssi_bars = min(10, max(1, int((rssi + 100) / 6)))
    rssi_bar_str = "█" * rssi_bars + "░" * (10 - rssi_bars)
    table.add_row("Wi-Fi Signal", f"[{rssi_bar_str}] {rssi} dBm ({state.wifi_ssid})")

    # Pre-Diode V_sense bar
    v = state.v_sense
    v_bars = min(15, max(0, int((v / 3.3) * 15)))
    v_bar_str = "█" * v_bars + "░" * (15 - v_bars)
    v_color = "green" if v >= 2.0 else "red"
    table.add_row("Pre-Diode V_sense", f"[{v_color}][{v_bar_str}] {v:.3f} V[/] (Nominal: 3.21V)")
    table.add_row("Raw ADC Reading", f"{state.raw_adc} / 4095 counts (11dB Atten)")
    table.add_row("Telemetry Rate", f"{state.heartbeat_hz:.1f} Hz (Seq #{state.seq}) | Packets: {state.packet_count}")
    table.add_row("AC Grid Status", f"{status_tag} | Hold-up Margin: 0.575 ms")

    return Panel(
        table,
        title="[bold cyan]📡 KUADRAN 1: SENTRY HARDWARE TELEMETRY[/]",
        border_style="cyan",
        box=box.ROUNDED
    )


def build_top_right_pane() -> Panel:
    """QUADRANT 2: Network Watcher & Tri-Path Decision Engine."""
    now = time.perf_counter()
    elapsed_hb = now - state.last_heartbeat_time if state.last_heartbeat_time > 0 else 999.0
    timeout_threshold = state.cfg.get("heartbeat_timeout_ms", 750) / 1000.0

    table = Table(box=box.SIMPLE, show_header=False, expand=True, padding=(0, 1))
    table.add_column("Key", style="bold cyan", width=18)
    table.add_column("Val", style="bold white")

    # Gateway info
    gw_status = "[bold green]ONLINE[/]" if state.gateway_online else "[bold red]UNREACHABLE[/]"
    table.add_row("Default Gateway", f"{state.gateway_ip} [{gw_status}] ({state.gateway_latency_ms} ms)")
    table.add_row("Workstation Host", f"{state.host_ip} ({state.wifi_ssid})")

    # Watchdog timer
    wd_ratio = max(0.0, min(1.0, 1.0 - (elapsed_hb / timeout_threshold)))
    wd_bars = int(wd_ratio * 15)
    wd_bar_str = "█" * wd_bars + "░" * (15 - wd_bars)
    wd_color = "green" if wd_ratio > 0.4 else "red"
    table.add_row("Watchdog Timer", f"[{wd_color}][{wd_bar_str}][/] Elapsed: {elapsed_hb:.2f}s / {timeout_threshold:.2f}s")

    # Decision Paths
    p_a = "[bold green]ARMED (Standby)[/]" if state.grid_state == 1 else "[bold red]TRIGGERED[/]"
    p_b = "[bold green]ARMED[/]" if (elapsed_hb < timeout_threshold or state.gateway_online) else "[bold red]TRIGGER CONDITION MET[/]"
    p_c = "[bold green]ARMED[/]" if elapsed_hb < 5.0 else "[bold red]STAGED TIMEOUT MET[/]"

    table.add_row("Path A (Fast-Path)", f"{p_a} (Zero Latency Instant UDP Burst)")
    table.add_row("Path B (Dual Fail)", f"{p_b} (Heartbeat Dropout > 750ms AND GW Down)")
    table.add_row("Path C (Fallback)", f"{p_c} (Heartbeat Lost > 5.00s AND GW Up)")
    grace_sec = state.cfg.get("startup_grace_seconds", 15)
    table.add_row("Startup Guard", f"Active (Grace Period Protection: {grace_sec}s Safe)")

    return Panel(
        table,
        title="[bold magenta]🌐 KUADRAN 2: NETWORK & TRI-PATH DECISION[/]",
        border_style="magenta",
        box=box.ROUNDED
    )


def build_bottom_left_pane() -> Panel:
    """QUADRANT 3: Office Rescue & Memory Shield Monitor."""
    table = Table(box=box.SIMPLE, show_header=False, expand=True, padding=(0, 1))
    table.add_column("Key", style="bold cyan", width=18)
    table.add_column("Val", style="bold white")

    # Office apps
    w_count = len(state.word_docs)
    x_count = len(state.excel_docs)
    p_count = len(state.ppt_docs)

    w_str = f"[bold green]{w_count} Dokumen Aktif[/]" if w_count > 0 else "[dim]Tidak ada dokumen[/]"
    x_str = f"[bold green]{x_count} Workbook Aktif[/]" if x_count > 0 else "[dim]Tidak ada dokumen[/]"
    p_str = f"[bold green]{p_count} Presentasi Aktif[/]" if p_count > 0 else "[dim]Tidak ada dokumen[/]"

    table.add_row("Microsoft Word", f"{w_str} (Auto-save Reverse Iteration)")
    table.add_row("Microsoft Excel", f"{x_str} (Zero Data Loss Protection)")
    table.add_row("PowerPoint", f"{p_str} (DisplayAlerts=ppAlertsNone)")

    # Protected processes
    _, wl_summary = load_whitelist_summary()
    table.add_row("Protected Whitelist", wl_summary)
    table.add_row("Process Manager", "Two-Stage Graceful (WM_CLOSE -> 2.0s Grace -> Terminate)")
    
    # Backup folder info
    free_gb = 0
    try:
        total, used, free = shutil.disk_usage("C:\\")
        free_gb = round(free / (1024**3), 1)
    except Exception:
        pass
    table.add_row("Backup Storage", f"{BACKUP_DIR} ({free_gb} GB Free Disk)")

    return Panel(
        table,
        title="[bold yellow]📄 KUADRAN 3: OFFICE RESCUE & PROCESS SHIELD[/]",
        border_style="yellow",
        box=box.ROUNDED
    )


def build_bottom_right_pane() -> Panel:
    """QUADRANT 4: Master Orchestrator Cockpit & Command Stream."""
    table = Table(box=box.SIMPLE, show_header=False, expand=True, padding=(0, 1))
    table.add_column("Item", style="bold cyan", width=18)
    table.add_column("Value", style="bold white")

    # Mode & State
    if state.dry_run:
        mode_str = "[bold green]DRY_RUN = True (SIMULATION SAFE)[/]"
    elif state.enable_os_shutdown:
        mode_str = "[bold red blink]LIVE PRODUCTION SHUTDOWN[/]"
    else:
        mode_str = "[bold yellow]LIVE SAVE & END-TASK (SHUTDOWN OFF)[/]"
    state_color = "green" if state.contingency_state.startswith("IDLE") else "red"
    table.add_row("System Mode", mode_str)
    table.add_row("Orchestrator State", f"[{state_color}]{state.contingency_state}[/]")

    # Hotkey instructions
    hotkeys = "[yellow][Space][/] Abort | [yellow][T][/] Sim Test | [yellow][D][/] Toggle DryRun | [yellow][O][/] Backup | [yellow][K][/] Kill Daemon | [yellow][Q][/] Quit"
    table.add_row("Interactive Keys", hotkeys)

    # Mini event stream
    event_lines = []
    with state.lock:
        for ts, lvl, msg in state.events[-4:]:
            lvl_color = "green" if lvl == "INFO" else ("yellow" if lvl == "WARN" else "bold red")
            event_lines.append(f"[{lvl_color}][{ts}] [{lvl}][/{lvl_color}] {msg}")
    
    event_content = "\n".join(event_lines) if event_lines else "[dim]Waiting for events...[/]"
    
    group = Group(
        table,
        Panel(Text.from_markup(event_content), title="[bold]Rolling Audit Stream[/]", box=box.SQUARE, border_style="dim")
    )

    return Panel(
        group,
        title="[bold green]🛡️ KUADRAN 4: MASTER COCKPIT & CONTROLS[/]",
        border_style="green",
        box=box.ROUNDED
    )


# =========================================================================
# UNIFIED LAYOUT RENDERER
# =========================================================================

def build_unified_layout() -> Layout:
    """Composes the 4 quadrant panes into a 2x2 unified grid layout."""
    layout = Layout()
    layout.split_column(
        Layout(name="header", size=3),
        Layout(name="top_row", ratio=1),
        Layout(name="bottom_row", ratio=1)
    )
    layout["top_row"].split_row(
        Layout(name="top_left", ratio=1),
        Layout(name="top_right", ratio=1)
    )
    layout["bottom_row"].split_row(
        Layout(name="bottom_left", ratio=1),
        Layout(name="bottom_right", ratio=1)
    )

    # Header banner
    ts_now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    header_text = Text()
    header_text.append(
        f"⚡ BCO-CONTINGENCY v{BCO_VERSION} — 4-WINDOW TELEMETRY COCKPIT (AM5 WORKSTATION)  ",
        style="bold white on blue",
    )
    header_text.append(f"[{ts_now}]", style="bold yellow on blue")
    layout["header"].update(Panel(header_text, box=box.SQUARE, style="white on blue"))

    layout["top_left"].update(build_top_left_pane())
    layout["top_right"].update(build_network_decision_pane())
    layout["bottom_left"].update(build_bottom_left_pane())
    layout["bottom_right"].update(build_master_control_pane())

    return layout


# Alias functions for clean naming
build_network_decision_pane = build_top_right_pane
build_office_shield_pane = build_bottom_left_pane
build_master_control_pane = build_bottom_right_pane


# =========================================================================
# WINDOW SNAPPING (ARES TRADING MOVEWINDOW PATTERN)
# =========================================================================

def snap_console_window(quadrant: str) -> bool:
    """Snaps console window to primary monitor quadrant via Windows User32 API."""
    try:
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if not hwnd:
            return False

        rect = wintypes.RECT()
        SPI_GETWORKAREA = 48
        ctypes.windll.user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0)
        work_w = rect.right - rect.left
        work_h = rect.bottom - rect.top
        half_w = work_w // 2
        half_h = work_h // 2

        q = quadrant.lower().strip().replace("_", "-")
        title_map = {
            "top-left": "BCO COCKPIT [KUADRAN 1] - SENTRY HARDWARE TELEMETRY",
            "top-right": "BCO COCKPIT [KUADRAN 2] - NETWORK & TRI-PATH ENGINE",
            "bottom-left": "BCO COCKPIT [KUADRAN 3] - OFFICE RESCUE & PROCESS SHIELD",
            "bottom-right": "BCO COCKPIT [KUADRAN 4] - MASTER ORCHESTRATOR & CONTROLS",
        }

        if q in ("top-left", "tl", "1"):
            x, y = rect.left, rect.top
            title = title_map["top-left"]
        elif q in ("top-right", "tr", "2"):
            x, y = rect.left + half_w, rect.top
            title = title_map["top-right"]
        elif q in ("bottom-left", "bl", "3"):
            x, y = rect.left, rect.top + half_h
            title = title_map["bottom-left"]
        elif q in ("bottom-right", "br", "4"):
            x, y = rect.left + half_w, rect.top + half_h
            title = title_map["bottom-right"]
        else:
            return False

        try:
            ctypes.windll.kernel32.SetConsoleTitleW(title)
        except Exception:
            pass

        ctypes.windll.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        ctypes.windll.user32.MoveWindow(hwnd, x, y, half_w, half_h, True)
        return True
    except Exception:
        return False


# =========================================================================
# KEYBOARD INPUT HANDLER
# =========================================================================

def handle_hotkeys():
    """Polls non-blocking keyboard input via msvcrt on Windows."""
    global _sim_process
    if not MSVCRT_AVAILABLE:
        return
    if msvcrt.kbhit():
        ch = msvcrt.getch()
        # Handle special keys
        if ch in (b' ', b'\x1b'):  # Space or Esc
            state.contingency_state = "IDLE / ARMED"
            state.add_event("INFO", "Contingency manually reset/aborted by user hotkey.")
        elif ch in (b't', b'T'):
            if _sim_process is not None and _sim_process.poll() is None:
                state.add_event("WARN", "Simulation test already running; ignoring duplicate [T].")
                return
            state.contingency_state = "PRE_ALERT (COUNTDOWN)"
            state.add_event("WARN", "Manual simulation test triggered by hotkey [T]!")
            daemon_script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bco_daemon.py")
            try:
                _sim_process = subprocess.Popen([sys.executable, daemon_script, "--simulate-blackout", "--quick"])
            except Exception as e:
                state.add_event("CRIT", f"Failed to launch simulation: {e}")
        elif ch in (b'k', b'K'):
            try:
                os.makedirs(LOG_DIR, exist_ok=True)
                with open(STOP_FLAG_FILE, "w", encoding="utf-8") as f:
                    f.write("STOP_REQUESTED_FROM_TUI\n")
                stop_ps1 = os.path.join(ROOT_DIR, "scripts", "stop_bco.ps1")
                if os.path.exists(stop_ps1):
                    subprocess.Popen(
                        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", stop_ps1],
                        creationflags=CREATE_NO_WINDOW,
                    )
                state.contingency_state = "STOPPED_BY_USER"
                state.add_event("WARN", "Kill-switch [K] activated: stopping background daemon.")
            except Exception as e:
                state.add_event("CRIT", f"Failed to trigger kill-switch [K]: {e}")
        elif ch in (b'd', b'D'):
            state.dry_run = not state.dry_run
            try:
                raw_cfg = {}
                if os.path.exists(CONFIG_PATH):
                    with open(CONFIG_PATH, "r", encoding="utf-8-sig") as f:
                        raw_cfg = json.load(f)
                raw_cfg["dry_run"] = state.dry_run
                with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                    json.dump(raw_cfg, f, indent=2)
            except Exception:
                pass
            state.add_event("INFO", f"Dry Run mode changed to: {state.dry_run}")
        elif ch in (b'o', b'O'):
            os.makedirs(BACKUP_DIR, exist_ok=True)
            os.startfile(BACKUP_DIR)
            state.add_event("INFO", f"Opened backup folder: {BACKUP_DIR}")
        elif ch in (b'q', b'Q'):
            state.running = False
            state.add_event("INFO", "Quit requested by user hotkey [Q].")


# =========================================================================
# MAIN EXECUTION ENTRYPOINT
# =========================================================================

def run_cockpit(mode: str = "unified", pane: Optional[str] = None):
    cols, rows = shutil.get_terminal_size((120, 36))
    console = Console(width=max(80, cols - 1), force_terminal=True)

    # Start background threads
    threading.Thread(target=udp_listener_worker, daemon=True).start()
    threading.Thread(target=live_state_sync_worker, daemon=True).start()
    threading.Thread(target=gateway_watcher_worker, daemon=True).start()
    threading.Thread(target=office_interop_worker, daemon=True).start()

    if pane:
        snap_console_window(pane)
        pane_clean = pane.lower().strip().replace("_", "-")
        pane_map = {
            "top-left": build_top_left_pane,
            "1": build_top_left_pane,
            "top-right": build_top_right_pane,
            "2": build_top_right_pane,
            "bottom-left": build_bottom_left_pane,
            "3": build_bottom_left_pane,
            "bottom-right": build_bottom_right_pane,
            "4": build_bottom_right_pane
        }
        builder = pane_map.get(pane_clean, build_top_left_pane)

        with Live(builder(), refresh_per_second=4, console=console, screen=True) as live:
            while state.running:
                handle_hotkeys()
                live.update(builder())
                time.sleep(0.25)
    else:
        # Unified 2x2 mode
        with Live(build_unified_layout(), refresh_per_second=4, console=console, screen=True) as live:
            while state.running:
                handle_hotkeys()
                live.update(build_unified_layout())
                time.sleep(0.25)

    console.print("[bold green]BCO Cockpit closed cleanly.[/]")


if __name__ == "__main__":
    if "--test-render" in sys.argv:
        console = Console(width=120, force_terminal=True)
        console.print(build_unified_layout())
        sys.exit(0)
    elif "--pane" in sys.argv:
        idx = sys.argv.index("--pane")
        p = sys.argv[idx + 1] if idx + 1 < len(sys.argv) else "top-left"
        run_cockpit(pane=p)
    else:
        mode = "unified"
        for arg in sys.argv:
            if arg.startswith("--mode="):
                mode = arg.split("=")[1]
        run_cockpit(mode=mode)
