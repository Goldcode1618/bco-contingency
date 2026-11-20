"""
BCO Subsystem: Master Contingency Daemon (bco_daemon.py) — v1.4 Hardened
Orchestrates UDP heartbeat listener with fast-path packet parsing,
zero-subprocess native Win32 ICMP gateway/sentry reachability watcher,
active pre-trigger disconnect verification, live Active Time & Desktop health telemetry,
native Windows System Tray indicator, and 4-phase mitigation pipeline under strict dry_run safety.
"""

import os
import sys
import time
import json
import struct
import ctypes
import signal
import socket
import logging
from logging.handlers import RotatingFileHandler
import threading
import subprocess
from typing import Dict, Any, Optional, Tuple

# Ensure local src is in Python path
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)

from audit_logger import AuditLogger
from office_rescue import execute_office_rescue
from process_manager import mitigate_processes
from gui_countdown import run_countdown_modal
from system_monitor import SystemHealthMonitor
from tray_indicator import SystemTrayIndicator

logger = logging.getLogger("BCO.Daemon")
if sys.stderr is not None and not logging.getLogger().handlers:
    logging.basicConfig(level=logging.INFO, format="[%(asctime)s] [%(levelname)s] %(message)s")


def configure_file_logging(log_dir: str = r"C:\Contingency_Backup\Logs") -> str:
    """
    Configures persistent rotating file logging for all BCO.* loggers
    so headless pythonw.exe executions retain diagnostic logs on disk.
    """
    os.makedirs(log_dir, exist_ok=True)
    log_path = os.path.abspath(os.path.join(log_dir, "bco_daemon.log"))
    bco_root = logging.getLogger("BCO")
    bco_root.setLevel(logging.INFO)

    for existing in list(bco_root.handlers):
        if getattr(existing, "_bco_managed_file_handler", False):
            if os.path.abspath(getattr(existing, "baseFilename", "")) == log_path:
                return log_path
            bco_root.removeHandler(existing)
            try:
                existing.close()
            except Exception:
                pass

    handler = RotatingFileHandler(
        log_path,
        maxBytes=2 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    handler.setLevel(logging.INFO)
    handler.setFormatter(logging.Formatter("[%(asctime)s] [%(name)s] [%(levelname)s] %(message)s"))
    handler._bco_managed_file_handler = True  # type: ignore[attr-defined]
    bco_root.addHandler(handler)
    return log_path


# Mandatory Windows flag to prevent flashing conhost/CMD windows and focus stealing
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0
ERROR_ALREADY_EXISTS = 183
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


def acquire_single_instance_mutex(mutex_name: str = r"Local\BCO_MasterDaemon_Mutex") -> Optional[int]:
    """
    Acquires a named Windows OS mutex to guarantee single-instance execution.
    Returns the mutex handle if acquired, None if another instance already holds it,
    or -1 on non-Windows platforms.
    """
    if os.name != "nt":
        return -1
    try:
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.CreateMutexW(None, False, mutex_name)
        if not handle:
            return None
        if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            return None
        return int(handle)
    except Exception as e:
        logger.warning(f"Failed to acquire OS mutex '{mutex_name}': {e}")
        return -1


def release_single_instance_mutex(handle: Optional[int]) -> None:
    """Releases a previously acquired Windows OS mutex handle."""
    if os.name == "nt" and handle and handle > 0:
        try:
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(handle))
        except Exception:
            pass


def _is_valid_ipv4(ip: str) -> bool:
    parts = ip.split(".")
    if len(parts) != 4:
        return False
    try:
        socket.inet_aton(ip)
        return ip != "0.0.0.0"
    except OSError:
        return False


def icmp_ping_native(ip: str, timeout_ms: int = 200) -> Optional[bool]:
    """
    Performs a native in-process Windows ICMP Echo Request via iphlpapi.dll (IcmpSendEcho).
    ZERO subprocess spawning, ZERO ping.exe, ZERO console flashing.
    Returns True (reachable), False (unreachable/timeout), or None if native API unavailable.
    """
    if os.name != "nt" or not _is_valid_ipv4(ip):
        return None
    try:
        iphlpapi = ctypes.windll.iphlpapi
        iphlpapi.IcmpCreateFile.restype = ctypes.c_void_p
        iphlpapi.IcmpCloseHandle.argtypes = [ctypes.c_void_p]
        iphlpapi.IcmpSendEcho.argtypes = [
            ctypes.c_void_p,   # IcmpHandle
            ctypes.c_uint32,   # DestinationAddress (IPAddr in network byte order)
            ctypes.c_void_p,   # RequestData
            ctypes.c_uint16,   # RequestSize
            ctypes.c_void_p,   # RequestOptions
            ctypes.c_void_p,   # ReplyBuffer
            ctypes.c_uint32,   # ReplySize
            ctypes.c_uint32,   # Timeout (ms)
        ]
        iphlpapi.IcmpSendEcho.restype = ctypes.c_uint32

        icmp_handle = iphlpapi.IcmpCreateFile()
        if not icmp_handle or icmp_handle == INVALID_HANDLE_VALUE:
            return None

        try:
            # IPAddr is 32-bit unsigned integer matching inet_addr (network byte order in memory)
            addr_u32 = struct.unpack("<I", socket.inet_aton(ip))[0]
            payload = b"BCO_PING"
            reply_buf = ctypes.create_string_buffer(256)
            reply_count = iphlpapi.IcmpSendEcho(
                icmp_handle,
                addr_u32,
                payload,
                len(payload),
                None,
                reply_buf,
                len(reply_buf),
                max(50, int(timeout_ms)),
            )
            if reply_count > 0:
                # ICMP_ECHO_REPLY: Address (4 bytes) + Status (4 bytes, 0 == IP_SUCCESS)
                status = struct.unpack_from("<I", reply_buf.raw, 4)[0]
                return status == 0
            return False
        finally:
            iphlpapi.IcmpCloseHandle(icmp_handle)
    except Exception:
        return None


def probe_host_reachable(ip: str, check_tcp: bool = True, timeout_ms: int = 200) -> bool:
    """
    Tests host reachability via fast non-blocking TCP probes (optional) and native Win32 ICMP.
    Falls back to silent CREATE_NO_WINDOW ping only when native ICMP API is unavailable.
    """
    if not _is_valid_ipv4(ip):
        return False

    if check_tcp:
        tcp_timeout = max(0.08, min(0.25, timeout_ms / 1000.0))
        for test_port in (80, 53, 443):
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(tcp_timeout)
            try:
                s.connect((ip, test_port))
                s.close()
                return True
            except Exception:
                try:
                    s.close()
                except Exception:
                    pass

    native_res = icmp_ping_native(ip, timeout_ms=timeout_ms)
    if native_res is not None:
        return native_res

    # Fallback only if native iphlpapi is unavailable (always CREATE_NO_WINDOW)
    try:
        cmd = ["ping", "-n", "1", "-w", str(max(100, int(timeout_ms))), ip]
        res = subprocess.run(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW,
        )
        return res.returncode == 0
    except Exception:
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


def parse_udp_payload(raw_data: bytes) -> Optional[Any]:
    """
    Safely parses raw UDP byte payload into a JSON object/dict without crashing on malformed input.
    Returns parsed JSON or None if invalid.
    """
    try:
        text = raw_data.decode("utf-8", errors="replace").strip()
        if not text:
            return None
        return json.loads(text)
    except Exception as e:
        logger.debug(f"Malformed non-JSON UDP payload received ({len(raw_data)} bytes): {e}")
        return None


def evaluate_decision_tree(elapsed_heartbeat: float, gateway_online: bool, heartbeat_timeout_sec: float) -> Optional[str]:
    """
    Evaluates the 3-path contingency decision tree:
      - Path A: Fast-Path Emergency packet (handled via UDP listener -> main loop)
      - Path B: Dual Link Failure (Heartbeat missing > timeout AND Gateway unreachable)
      - Path C: Staged Fallback Timeout (Heartbeat missing > 5.0s while Gateway remains online)
    Returns a trigger reason string if verification/mitigation must be evaluated, or None.
    """
    # Path B: Dual Link Watcher Evaluation (must precede Path C so dual-link failure is classified accurately)
    if elapsed_heartbeat > heartbeat_timeout_sec and not gateway_online:
        return f"PATH_B_DUAL_LINK_FAILURE: Heartbeat missing for {elapsed_heartbeat:.2f}s (> {heartbeat_timeout_sec}s) AND Gateway router is unreachable"

    # Path C: Staged Fallback Timeout (> 5.0 seconds)
    if elapsed_heartbeat > 5.0:
        return f"PATH_C_STAGED_FALLBACK_TIMEOUT: Heartbeat missing for {elapsed_heartbeat:.2f}s (> 5.0s) despite gateway reachability"

    return None


class MasterDaemon:
    def __init__(self, config_path: str = r"C:\Antigravity\BCO-CONTINGENCY\config\orchestrator_config.json"):
        self.config_path = config_path
        self.config = self._load_config()

        self.dry_run = bool(self.config.get("dry_run", True))
        self.udp_port = int(self.config.get("udp_port", 50505))
        raw_gw = str(self.config.get("gateway_ip", "auto")).strip()
        self.gateway_ip = discover_default_gateway() if raw_gw.lower() in ("", "auto") else raw_gw
        self.heartbeat_timeout_sec = float(self.config.get("heartbeat_timeout_ms", 750)) / 1000.0
        self.startup_grace_sec = float(self.config.get("startup_grace_seconds", 15.0))
        self.require_heartbeat_to_arm = bool(self.config.get("require_heartbeat_to_arm", True))
        self.abort_cooldown_sec = float(self.config.get("abort_cooldown_seconds", 300.0))
        self.countdown_seconds = int(self.config.get("countdown_seconds", 10))
        self.disconnect_verify_sec = float(self.config.get("disconnect_verify_seconds", 3.0))
        self.fast_path_verify_sec = float(self.config.get("fast_path_verify_seconds", 0.4))
        self.allow_path_c_trigger = bool(self.config.get("allow_path_c_trigger", True))
        self.auto_cancel_countdown_on_recovery = bool(self.config.get("auto_cancel_countdown_on_recovery", True))
        self.enable_tray_icon = bool(self.config.get("enable_tray_icon", True))
        self.backup_dir = str(self.config.get("backup_dir", r"C:\Contingency_Backup"))

        self.running = False
        self.start_time = time.perf_counter()
        self.last_heartbeat_time = self.start_time
        self.abort_cooldown_until = 0.0
        self.verify_backoff_until = 0.0
        self.first_heartbeat_received = False
        self.gateway_online = True
        self.contingency_triggered = False
        self.contingency_state = "WAITING_FOR_SENTRY" if self.require_heartbeat_to_arm else "IDLE / ARMED"
        self.trigger_reason = ""
        self.last_verification_summary: Dict[str, Any] = {}
        self.pipeline_lock = threading.Lock()
        self._state_write_lock = threading.Lock()
        self._pending_fast_path_reason: Optional[str] = None
        self._wakeup_event = threading.Event()
        self.log_dir = os.path.join(self.backup_dir, "Logs")
        self.live_state_path = os.path.join(self.log_dir, "bco_live_state.json")
        self.stop_flag_path = os.path.join(self.log_dir, "bco_stop.flag")
        self.pid_file_path = os.path.join(self.log_dir, "bco_daemon.pid")
        self.last_telemetry: Dict[str, Any] = {}

        self.log_file_path = configure_file_logging(self.log_dir)
        drive_root = os.path.splitdrive(os.path.abspath(self.backup_dir))[0] + "\\"
        self.system_monitor = SystemHealthMonitor(backup_drive=drive_root if len(drive_root) >= 2 else "C:\\")
        self._tray: Optional[SystemTrayIndicator] = None
        self.auditor = AuditLogger(
            log_dir=self.log_dir,
            dry_run=self.dry_run
        )

    def _load_config(self) -> Dict[str, Any]:
        default_config = {
            "dry_run": True,
            "udp_port": 50505,
            "gateway_ip": "auto",
            "heartbeat_timeout_ms": 750,
            "startup_grace_seconds": 15,
            "require_heartbeat_to_arm": True,
            "abort_cooldown_seconds": 300,
            "countdown_seconds": 10,
            "disconnect_verify_seconds": 3.0,
            "fast_path_verify_seconds": 0.4,
            "allow_path_c_trigger": True,
            "auto_cancel_countdown_on_recovery": True,
            "enable_tray_icon": True,
            "backup_dir": r"C:\Contingency_Backup",
        }
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                    default_config.update(loaded)
                logger.info(f"Loaded orchestrator configuration from: {self.config_path}")
            except Exception as e:
                logger.error(f"Failed to load config: {e}. Using defaults.")
        return default_config

    def build_live_snapshot(self, sentry_ip: str = "", payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Builds an up-to-date snapshot including telemetry, Active Time, and Desktop health."""
        if payload:
            self.last_telemetry = payload
        v_sense = float(self.last_telemetry.get("v_sense", 0.0))
        hb_age = round(max(0.0, time.perf_counter() - self.last_heartbeat_time), 3) if self.first_heartbeat_received else -1.0
        health = self.system_monitor.sample()
        return {
            "timestamp_epoch": time.time(),
            "daemon_pid": os.getpid(),
            "udp_port": self.udp_port,
            "sentry_connected": self.first_heartbeat_received,
            "sentry_ip": sentry_ip or self.last_telemetry.get("sentry_ip", "Waiting..."),
            "v_sense": v_sense,
            "raw_adc": int((v_sense / 3.3) * 4095) if v_sense > 0 else 0,
            "rssi": int(self.last_telemetry.get("rssi", -99)),
            "seq": int(self.last_telemetry.get("seq", 0)),
            "grid_state": int(self.last_telemetry.get("grid_state", 1)),
            "status": str(self.last_telemetry.get("status", "HEALTHY" if self.first_heartbeat_received else "WAITING")),
            "heartbeat_age_sec": hb_age,
            "gateway_ip": self.gateway_ip,
            "gateway_online": self.gateway_online,
            "contingency_state": self.contingency_state,
            "trigger_reason": self.trigger_reason,
            "dry_run": self.dry_run,
            "active_time_sec": health["active_time_sec"],
            "active_time_hms": health["active_time_hms"],
            "desktop_condition": health["desktop_condition"],
            "system_health": health,
            "last_verification": self.last_verification_summary,
        }

    def _write_live_state(self, sentry_ip: str = "", payload: Optional[Dict[str, Any]] = None):
        """Atomically persists latest telemetry + Active Time + System Health snapshot for IPC."""
        with self._state_write_lock:
            state_snapshot = self.build_live_snapshot(sentry_ip=sentry_ip, payload=payload)
            tmp_path = self.live_state_path + ".tmp"
            try:
                os.makedirs(os.path.dirname(self.live_state_path), exist_ok=True)
                with open(tmp_path, "w", encoding="utf-8") as f:
                    json.dump(state_snapshot, f)
                os.replace(tmp_path, self.live_state_path)
            except Exception:
                pass

    def _udp_listener_worker(self):
        """Listens for inbound UDP packets from ESP32-C3 hardware sentry node."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("0.0.0.0", self.udp_port))
            sock.settimeout(0.2)
            logger.info(f"UDP Listener active on 0.0.0.0:{self.udp_port}")

            while self.running:
                try:
                    data, addr = sock.recvfrom(2048)
                    payload = parse_udp_payload(data)

                    if payload is not None and isinstance(payload, dict):
                        status_str = str(payload.get("status", "")).upper()
                        grid_state = payload.get("grid_state")

                        if status_str == "MAINS_FAIL" or grid_state == 0:
                            self._write_live_state(
                                sentry_ip=addr[0],
                                payload={**payload, "sentry_ip": addr[0], "grid_state": 0, "status": "MAINS_FAIL"},
                            )
                            now = time.perf_counter()
                            with self.pipeline_lock:
                                in_cooldown = now < self.abort_cooldown_until
                                already_active = self.contingency_triggered or (self._pending_fast_path_reason is not None)
                                should_queue = (not in_cooldown) and (not already_active)
                                if should_queue:
                                    self._pending_fast_path_reason = "FAST_PATH_MAINS_FAIL_PACKET"
                            if should_queue:
                                logger.critical(f"PATH A CANDIDATE: Fast-Path MAINS_FAIL packet from {addr}: {payload}")
                                self._wakeup_event.set()
                            elif in_cooldown:
                                logger.debug(f"Suppressed Path A MAINS_FAIL packet from {addr} during abort cooldown.")
                        else:
                            # Routine healthy heartbeat datagram received
                            was_unarmed = not self.first_heartbeat_received
                            self.last_heartbeat_time = time.perf_counter()
                            self.first_heartbeat_received = True
                            if not self.contingency_triggered and self.contingency_state in (
                                "WAITING_FOR_SENTRY",
                                "SENTRY_DISCONNECTED (GATEWAY_OK)",
                                "SENTRY_DEGRADED (UDP_DROP)",
                                "DISARMED_COOLDOWN",
                            ):
                                self.contingency_state = "IDLE / ARMED"
                            if was_unarmed:
                                logger.info(
                                    f"ESP32-C3 Sentry connected from {addr[0]} "
                                    f"(v_sense={payload.get('v_sense')}V, rssi={payload.get('rssi')}dBm) -> ARMED."
                                )
                            self._write_live_state(
                                sentry_ip=addr[0],
                                payload={**payload, "sentry_ip": addr[0], "status": "HEALTHY"},
                            )
                            logger.debug(f"Heartbeat updated from {addr} (seq: {payload.get('seq')})")
                    else:
                        logger.debug(f"Ignored invalid UDP payload from {addr}")

                except socket.timeout:
                    continue
                except Exception as e:
                    if self.running:
                        logger.debug(f"UDP listener exception: {e}")
        except Exception as e:
            logger.error(f"Failed to bind UDP port {self.udp_port}: {e}")
        finally:
            sock.close()

    def _probe_gateway_active(self) -> bool:
        """Actively tests gateway reachability via TCP + native Win32 ICMP (zero subprocess)."""
        return probe_host_reachable(self.gateway_ip, check_tcp=True, timeout_ms=200)

    def _probe_host_icmp(self, ip: str) -> bool:
        """Actively tests a peer host (e.g., ESP32 Sentry) via native ICMP only."""
        if not _is_valid_ipv4(ip) or ip.startswith("127."):
            return False
        return probe_host_reachable(ip, check_tcp=False, timeout_ms=200)

    def _gateway_watcher_worker(self):
        """Periodically tests TCP + native ICMP reachability to default gateway router (zero console flash)."""
        logger.info(f"Gateway Watcher monitoring router: {self.gateway_ip} (native ICMP, 0 subprocess)")
        while self.running:
            is_up = self._probe_gateway_active()
            self.gateway_online = is_up
            time.sleep(0.5 if is_up else 1.0)

    def is_stop_requested(self) -> bool:
        """Checks whether an external kill-switch flag (bco_stop.flag) has been raised."""
        return os.path.exists(self.stop_flag_path)

    def request_clean_stop(self, reason: str = "TRAY_MENU_STOP") -> None:
        """Cleanly halts the daemon (used by System Tray stop menu & signal handlers)."""
        try:
            os.makedirs(self.log_dir, exist_ok=True)
            with open(self.stop_flag_path, "w", encoding="utf-8") as f:
                f.write(f"STOP_REQUESTED_{reason} {time.time():.0f}\n")
        except Exception as e:
            logger.debug(f"Could not write stop flag during {reason}: {e}")
        self.contingency_state = "STOPPED_BY_USER"
        self.running = False
        self._wakeup_event.set()
        self._write_live_state()

    def _write_pid_file(self) -> None:
        try:
            os.makedirs(self.log_dir, exist_ok=True)
            with open(self.pid_file_path, "w", encoding="utf-8") as f:
                f.write(str(os.getpid()))
        except Exception:
            pass

    def _remove_pid_file(self) -> None:
        try:
            if os.path.exists(self.pid_file_path):
                os.remove(self.pid_file_path)
        except Exception:
            pass

    def should_skip_timeout_evaluation(self, now: float) -> bool:
        """
        Skip Path B/C evaluation while a mitigation modal is active,
        during abort cooldown or verification backoff, before first hardware heartbeat
        when armed-only is enabled, or during initial startup grace period.
        """
        with self.pipeline_lock:
            if self.contingency_triggered:
                return True
        if now < self.abort_cooldown_until or now < self.verify_backoff_until:
            return True
        if self.require_heartbeat_to_arm and not self.first_heartbeat_received:
            return True
        if not self.first_heartbeat_received and (now - self.start_time) < self.startup_grace_sec:
            return True
        return False

    def verify_before_trigger(self, candidate_reason: str) -> Tuple[bool, str]:
        """
        Active Pre-Trigger Verification Gate:
        Inspects and double-checks actual device/network state BEFORE launching the
        10-second countdown modal or closing any application.
        Returns (should_trigger, verified_reason_or_cancel_code).
        """
        verify_started_at = time.perf_counter()
        reason_upper = str(candidate_reason or "").upper()
        is_fast_path = "MAINS_FAIL" in reason_upper or "FAST_PATH" in reason_upper

        if is_fast_path:
            self.contingency_state = "VERIFYING_MAINS_FAIL"
            self._write_live_state()
            window = max(0.0, self.fast_path_verify_sec)
            deadline = verify_started_at + window

            while time.perf_counter() < deadline:
                if not self.running or self.is_stop_requested():
                    return False, "STOP_REQUESTED_DURING_VERIFY"
                if self.last_heartbeat_time > verify_started_at:
                    logger.info("Fast-Path verification cancelled: healthy heartbeat arrived during confirmation window.")
                    self.contingency_state = "IDLE / ARMED"
                    self._write_live_state()
                    return False, "RECOVERED_HEALTHY_HEARTBEAT"
                time.sleep(0.05)

            gw_ok = self._probe_gateway_active()
            self.gateway_online = gw_ok
            self.last_verification_summary = {
                "path": "PATH_A",
                "verified": True,
                "gateway_online": gw_ok,
                "verify_window_sec": window,
                "timestamp": time.time(),
            }
            logger.warning(f"Pre-trigger verification CONFIRMED Path A MAINS_FAIL (gateway_online={gw_ok}).")
            return True, f"VERIFIED_{candidate_reason}"

        # Path B / Path C disconnect verification: actively check heartbeat recovery,
        # ESP32 ICMP reachability, and multi-probe Gateway reachability before countdown.
        self.contingency_state = "VERIFYING_DISCONNECT"
        self._write_live_state()
        last_sentry_ip = str(self.last_telemetry.get("sentry_ip", "")).strip()
        logger.warning(
            f"Disconnect detected ({candidate_reason}). Starting active pre-trigger verification "
            f"for {self.disconnect_verify_sec:.1f}s (sentry_ip={last_sentry_ip or 'N/A'}, gw={self.gateway_ip})..."
        )

        gw_success = 0
        gw_fail = 0
        sentry_icmp_alive = False
        deadline = verify_started_at + max(0.2, self.disconnect_verify_sec)
        probes_done = 0

        while True:
            if not self.running or self.is_stop_requested():
                return False, "STOP_REQUESTED_DURING_VERIFY"

            if self.last_heartbeat_time > verify_started_at:
                logger.info("Pre-trigger verification cancelled: ESP32 heartbeat recovered!")
                self.contingency_state = "IDLE / ARMED"
                self.last_verification_summary = {
                    "path": "DISCONNECT_VERIFY",
                    "verified": False,
                    "outcome": "RECOVERED_HEARTBEAT",
                    "timestamp": time.time(),
                }
                self._write_live_state()
                return False, "RECOVERED_HEARTBEAT_DURING_VERIFY"

            gw_ok = self._probe_gateway_active()
            self.gateway_online = gw_ok
            if gw_ok:
                gw_success += 1
            else:
                gw_fail += 1

            if _is_valid_ipv4(last_sentry_ip) and not last_sentry_ip.startswith("127."):
                if self._probe_host_icmp(last_sentry_ip):
                    sentry_icmp_alive = True

            probes_done += 1
            now = time.perf_counter()
            if now >= deadline and probes_done >= 2:
                break

            sleep_step = min(0.25, max(0.05, deadline - now)) if now < deadline else 0.1
            self._wakeup_event.wait(timeout=sleep_step)
            self._wakeup_event.clear()

        # Final heartbeat check after probes
        if self.last_heartbeat_time > verify_started_at:
            self.contingency_state = "IDLE / ARMED"
            self._write_live_state()
            return False, "RECOVERED_HEARTBEAT_DURING_VERIFY"

        # Case 1: ESP32 still responds to ICMP while Gateway is online -> transient UDP drop, NOT blackout!
        if sentry_icmp_alive and gw_success > 0:
            logger.warning(
                f"Pre-trigger verification ABORTED trigger: ESP32 ({last_sentry_ip}) still responds to ICMP "
                f"and Gateway ({self.gateway_ip}) is ONLINE. Treating as transient UDP drop (10s backoff)."
            )
            self.contingency_state = "SENTRY_DEGRADED (UDP_DROP)"
            self.verify_backoff_until = time.perf_counter() + 10.0
            self.last_verification_summary = {
                "path": "DISCONNECT_VERIFY",
                "verified": False,
                "outcome": "SENTRY_ALIVE_ICMP_ONLY",
                "gw_success": gw_success,
                "gw_fail": gw_fail,
                "sentry_icmp_alive": True,
                "timestamp": time.time(),
            }
            self._write_live_state()
            return False, "SENTRY_ALIVE_ICMP_ONLY"

        # Case 2: Dual-Link Failure confirmed (ESP32 completely silent AND Gateway failed every active probe)
        if gw_success == 0 and gw_fail >= 2:
            verified_reason = (
                f"VERIFIED_PATH_B_DUAL_LINK_FAILURE: ESP32 silent & Gateway {self.gateway_ip} "
                f"failed {gw_fail}/{gw_fail} active verification probes"
            )
            self.last_verification_summary = {
                "path": "PATH_B",
                "verified": True,
                "outcome": "DUAL_LINK_CONFIRMED",
                "gw_success": gw_success,
                "gw_fail": gw_fail,
                "sentry_icmp_alive": sentry_icmp_alive,
                "timestamp": time.time(),
            }
            logger.critical(f"Pre-trigger verification CONFIRMED: {verified_reason}")
            return True, verified_reason

        # Case 3: ESP32 verified completely offline (no UDP + no ICMP), while Gateway remains ONLINE
        if not self.allow_path_c_trigger:
            logger.warning(
                f"ESP32 ({last_sentry_ip or 'unknown'}) verified OFFLINE while Gateway {self.gateway_ip} is ONLINE. "
                "allow_path_c_trigger=False -> Disarming to SENTRY_DISCONNECTED (no shutdown/loop)."
            )
            self.first_heartbeat_received = False
            self.contingency_state = "SENTRY_DISCONNECTED (GATEWAY_OK)"
            self.last_verification_summary = {
                "path": "PATH_C",
                "verified": False,
                "outcome": "SENTRY_DISCONNECTED_WARN_ONLY",
                "gw_success": gw_success,
                "gw_fail": gw_fail,
                "sentry_icmp_alive": False,
                "timestamp": time.time(),
            }
            self._write_live_state()
            if self._tray:
                self._tray.notify(
                    "BCO: Sensor ESP32 Diskonek",
                    f"ESP32 terputus namun Gateway {self.gateway_ip} masih ONLINE. Sistem standby hingga ESP32 tersambung kembali.",
                    is_warning=True,
                )
            return False, "SENTRY_DISCONNECTED_WARN_ONLY"

        verified_reason = (
            f"VERIFIED_PATH_C_SENTRY_DISCONNECTED: ESP32 ({last_sentry_ip or 'N/A'}) verified offline "
            f"(no UDP & no ICMP for {self.disconnect_verify_sec:.1f}s) while Gateway {self.gateway_ip} is online"
        )
        self.last_verification_summary = {
            "path": "PATH_C",
            "verified": True,
            "outcome": "PATH_C_CONFIRMED",
            "gw_success": gw_success,
            "gw_fail": gw_fail,
            "sentry_icmp_alive": False,
            "timestamp": time.time(),
        }
        logger.warning(f"Pre-trigger verification CONFIRMED: {verified_reason}")
        return True, verified_reason

    def trigger_mitigation_pipeline(
        self,
        trigger_reason: str = "UDP_TIMEOUT_AND_GATEWAY_DOWN",
        respect_cooldown: bool = True,
    ) -> bool:
        """
        Executes the 4-phase contingency mitigation pipeline.
        Returns True if mitigation completed or user requested daemon stop,
        False if already active, in abort cooldown, auto-cancelled on recovery, or aborted by user.
        """
        with self.pipeline_lock:
            if respect_cooldown and time.perf_counter() < self.abort_cooldown_until:
                return False
            if self.contingency_triggered:
                return False
            self.contingency_triggered = True
            self.trigger_reason = trigger_reason
            self.contingency_state = "PRE_ALERT (COUNTDOWN)"

        self._write_live_state()
        logger.warning(f"!!! CONTINGENCY ACTIVATED: {trigger_reason} !!!")
        self.auditor.record_event(
            "TRIGGER",
            "BLACKOUT_CONFIRMED",
            {"reason": trigger_reason, "dry_run": self.dry_run}
        )

        # -------------------------------------------------------------
        # PHASE 1: Audio-Visual 10s Countdown Modal (with auto-recovery)
        # -------------------------------------------------------------
        logger.info("Executing Phase 1: GUI Modal Countdown...")
        self.auditor.record_event("PHASE_1_GUI", "COUNTDOWN_STARTED", {"seconds": self.countdown_seconds})

        countdown_started_at = time.perf_counter()
        is_sim_trigger = "SIMULATED" in str(trigger_reason).upper()
        recovery_fn = None
        if self.auto_cancel_countdown_on_recovery and not is_sim_trigger:
            recovery_fn = lambda: self.last_heartbeat_time > countdown_started_at
        stop_fn = lambda: self.is_stop_requested()

        try:
            countdown_result = run_countdown_modal(
                countdown_seconds=self.countdown_seconds,
                vocal_alert=True,
                trigger_reason=trigger_reason,
                recovery_check_fn=recovery_fn,
                stop_check_fn=stop_fn,
            )
        except TypeError:
            # Compatibility if a unit test monkeypatches run_countdown_modal with legacy signature
            countdown_result = run_countdown_modal(
                countdown_seconds=self.countdown_seconds,
                vocal_alert=True,
                trigger_reason=trigger_reason,
            )

        self.auditor.record_phase_result("PHASE_1_GUI", {"result": countdown_result})

        if countdown_result == "STOP_DAEMON":
            logger.warning("User requested FULL DAEMON STOP from countdown modal.")
            self.auditor.record_event("PHASE_1_GUI", "USER_STOPPED_DAEMON", {"action": "TERMINATE_DAEMON"})
            self.auditor.save_report()
            try:
                os.makedirs(self.log_dir, exist_ok=True)
                with open(self.stop_flag_path, "w", encoding="utf-8") as f:
                    f.write(f"STOP_REQUESTED_FROM_MODAL {time.time():.0f}\n")
            except Exception as e:
                logger.error(f"Failed to write stop flag at {self.stop_flag_path}: {e}")
            with self.pipeline_lock:
                self.contingency_triggered = False
                self.trigger_reason = ""
                self.contingency_state = "STOPPED_BY_USER"
                self._pending_fast_path_reason = None
                self.running = False
            self._write_live_state()
            return True

        if countdown_result == "AUTO_CANCELLED_RECOVERED":
            logger.info("Power/ESP32 heartbeat recovered during countdown! Auto-cancelling mitigation.")
            self.auditor.record_event("PHASE_1_GUI", "AUTO_CANCELLED_RECOVERED", {"action": "RESUME_ARMED"})
            self.auditor.save_report()
            with self.pipeline_lock:
                self.contingency_triggered = False
                self.trigger_reason = ""
                self.contingency_state = "IDLE / ARMED"
                self._pending_fast_path_reason = None
            self._write_live_state()
            return False

        if countdown_result == "CANCELLED":
            logger.info("User pressed Abort. Halting mitigation pipeline and entering abort cooldown.")
            self.auditor.record_event("PHASE_1_GUI", "USER_ABORTED", {"action": "RESUME_MONITORING"})
            self.auditor.save_report()
            now_reset = time.perf_counter()
            with self.pipeline_lock:
                self.contingency_triggered = False
                self.trigger_reason = ""
                self.contingency_state = "IDLE / ARMED"
                self._pending_fast_path_reason = None
                self.abort_cooldown_until = now_reset + self.abort_cooldown_sec
            self.last_heartbeat_time = now_reset
            self.start_time = now_reset
            self.first_heartbeat_received = False
            self._write_live_state()
            return False

        self.contingency_state = "EXECUTING_MITIGATION"
        self._write_live_state()

        # -------------------------------------------------------------
        # PHASE 2: Office Document Rescue (Word, Excel, PowerPoint)
        # -------------------------------------------------------------
        logger.info("Executing Phase 2: Office Document Rescue...")
        self.auditor.record_event("PHASE_2_OFFICE", "RESCUE_INVOKED", {"dry_run": self.dry_run})

        office_summary = execute_office_rescue(
            backup_dir=self.backup_dir,
            dry_run=self.dry_run
        )
        self.auditor.record_phase_result("PHASE_2_OFFICE", office_summary)

        # -------------------------------------------------------------
        # PHASE 3: Process Mitigation (WM_CLOSE to Non-Whitelist)
        # -------------------------------------------------------------
        logger.info("Executing Phase 3: Process Mitigation...")
        self.auditor.record_event("PHASE_3_PROCESS", "SCAN_AND_NOTIFY", {"dry_run": self.dry_run})

        process_summary = mitigate_processes(dry_run=self.dry_run)
        self.auditor.record_phase_result("PHASE_3_PROCESS", process_summary)

        # -------------------------------------------------------------
        # PHASE 4: Audit Finalization & OS Shutdown
        # -------------------------------------------------------------
        logger.info("Executing Phase 4: Audit Finalization & OS Shutdown...")
        self.auditor.record_phase_result(
            "PHASE_4_SHUTDOWN",
            {"dry_run": self.dry_run, "status": "SIMULATED_SUCCESS" if self.dry_run else "EXECUTING_SHUTDOWN"}
        )
        report_file = self.auditor.save_report()
        logger.info(f"Final forensic audit report saved to: {report_file}")

        if self.dry_run:
            self.contingency_state = "DRY_RUN_COMPLETED"
            self._write_live_state()
            logger.info("==========================================================================")
            logger.info("[DRY_RUN PROTECTED] Simulasi pemadaman OS berhasil tanpa shutdown nyata.")
            logger.info("Command: shutdown /s /f /t 0 (DILEWATI KARENA DRY_RUN = TRUE)")
            logger.info("==========================================================================")
        else:
            self.contingency_state = "SHUTDOWN_EXECUTING"
            self._write_live_state()
            logger.critical("PERINGATAN: Mengeksekusi penutupan sistem operasi nyata...")
            subprocess.run(["shutdown", "/s", "/f", "/t", "0"], creationflags=CREATE_NO_WINDOW)
        return True

    def _should_start_tray(self) -> bool:
        if not self.enable_tray_icon:
            return False
        if os.environ.get("BCO_DISABLE_TRAY", "").strip() == "1":
            return False
        if "PYTEST_CURRENT_TEST" in os.environ:
            return False
        return os.name == "nt"

    def run_daemon(self):
        """Main supervision loop implementing active pre-trigger verification & 3-path decision tree."""
        self.running = True
        self.start_time = time.perf_counter()
        self.last_heartbeat_time = self.start_time
        self.first_heartbeat_received = False
        self.system_monitor.reset_start_time()
        with self.pipeline_lock:
            self._pending_fast_path_reason = None
        self._wakeup_event.clear()
        self._write_pid_file()
        self._write_live_state()

        logger.info("=== Blackout Contingency Orchestrator Daemon Started (v1.4 Hardened + System Tray) ===")
        logger.info(
            f"Config: HeartbeatTimeout={self.heartbeat_timeout_sec}s, "
            f"DisconnectVerify={self.disconnect_verify_sec}s, FastPathVerify={self.fast_path_verify_sec}s, "
            f"RequireHeartbeatToArm={self.require_heartbeat_to_arm}, AllowPathC={self.allow_path_c_trigger}, "
            f"Gateway={self.gateway_ip}, UDP={self.udp_port}, Countdown={self.countdown_seconds}s, DryRun={self.dry_run}"
        )

        if self._should_start_tray():
            self._tray = SystemTrayIndicator(
                get_snapshot_fn=lambda: self.build_live_snapshot(),
                on_stop_request=lambda: self.request_clean_stop("TRAY_MENU"),
                log_file_path=self.log_file_path,
                icon_dir=os.path.join(self.log_dir, "icons"),
            )
            self._tray.start()

        t_udp = threading.Thread(target=self._udp_listener_worker, daemon=True)
        t_gw = threading.Thread(target=self._gateway_watcher_worker, daemon=True)

        t_udp.start()
        t_gw.start()

        try:
            last_state_write = 0.0
            last_health_log = self.start_time
            while self.running:
                if self.is_stop_requested():
                    logger.warning("Stop flag detected (bco_stop.flag). Shutting down daemon cleanly.")
                    self.contingency_state = "STOPPED_BY_USER"
                    self.running = False
                    self._write_live_state()
                    break

                self._wakeup_event.clear()
                pending_reason = None
                with self.pipeline_lock:
                    if self._pending_fast_path_reason is not None:
                        pending_reason = self._pending_fast_path_reason
                        self._pending_fast_path_reason = None

                now = time.perf_counter()
                if now - last_state_write >= 0.5:
                    self._write_live_state()
                    last_state_write = now

                if now - last_health_log >= 900.0:
                    health = self.system_monitor.sample()
                    logger.info(
                        f"[HEALTH] Active={health['active_time_hms']} | State={self.contingency_state} | "
                        f"GW={self.gateway_ip}({'UP' if self.gateway_online else 'DOWN'}) | {health['summary_line']}"
                    )
                    last_health_log = now

                if pending_reason is not None:
                    confirmed, verified_reason = self.verify_before_trigger(pending_reason)
                    if confirmed:
                        completed = self.trigger_mitigation_pipeline(trigger_reason=verified_reason)
                        if completed:
                            break
                elif not self.should_skip_timeout_evaluation(now):
                    elapsed_heartbeat = now - self.last_heartbeat_time

                    # Evaluate Decision Tree (Path B and Path C)
                    candidate_reason = evaluate_decision_tree(
                        elapsed_heartbeat=elapsed_heartbeat,
                        gateway_online=self.gateway_online,
                        heartbeat_timeout_sec=self.heartbeat_timeout_sec
                    )

                    if candidate_reason:
                        confirmed, verified_reason = self.verify_before_trigger(candidate_reason)
                        if confirmed:
                            completed = self.trigger_mitigation_pipeline(trigger_reason=verified_reason)
                            if completed:
                                break

                self._wakeup_event.wait(timeout=0.05)
        except KeyboardInterrupt:
            logger.info("Daemon interrupted by user (Ctrl+C). Exiting cleanly.")
        finally:
            self.running = False
            if self._tray:
                self._tray.stop()
                self._tray = None
            self._remove_pid_file()


def _install_signal_handlers(daemon: MasterDaemon) -> None:
    def _handle_stop(signum, frame):
        logger.info(f"Received stop signal ({signum}). Exiting daemon cleanly.")
        daemon.contingency_state = "STOPPED_BY_SIGNAL"
        daemon.running = False
        daemon._wakeup_event.set()

    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, _handle_stop)
            except Exception:
                pass


if __name__ == "__main__":
    configure_file_logging(r"C:\Contingency_Backup\Logs")
    is_sim = "--simulate-blackout" in sys.argv
    mutex_name = r"Local\BCO_SimModal_Mutex" if is_sim else r"Local\BCO_MasterDaemon_Mutex"
    mutex_handle = acquire_single_instance_mutex(mutex_name)
    if mutex_handle is None:
        logger.warning(f"Another instance holds mutex '{mutex_name}'. Exiting duplicate launch.")
        sys.exit(0)

    try:
        daemon = MasterDaemon()
        _install_signal_handlers(daemon)

        if is_sim:
            print("--- SIMULATING INSTANT BLACKOUT TRIGGER ---")
            daemon.countdown_seconds = 3 if "--quick" in sys.argv else 5
            daemon.trigger_mitigation_pipeline(trigger_reason="SIMULATED_BLACKOUT_TEST", respect_cooldown=False)
        else:
            if os.path.exists(daemon.stop_flag_path):
                logger.warning(f"Stop flag exists at {daemon.stop_flag_path}. Launch via RUN_BCO.bat cleanly. Exiting.")
                sys.exit(0)
            daemon.run_daemon()
    except Exception:
        logger.exception("Unhandled fatal exception in BCO daemon")
        raise
    finally:
        release_single_instance_mutex(mutex_handle)
