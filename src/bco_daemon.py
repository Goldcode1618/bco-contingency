"""
BCO Subsystem: Master Contingency Daemon (bco_daemon.py) — v1.4 Hardened
Orchestrates UDP heartbeat listener with fast-path packet parsing,
zero-subprocess native Win32 ICMP gateway/sentry reachability watcher,
active pre-trigger disconnect verification, live Active Time & Desktop health telemetry,
native Windows System Tray indicator, and 4-phase mitigation pipeline under strict dry_run safety.
"""

import re
import os
import sys
import time
import datetime
import json
import struct
import ctypes
import ctypes.wintypes as wintypes
import signal
import socket
import logging
from logging.handlers import RotatingFileHandler
import threading
import subprocess
from typing import Dict, Any, List, Optional, Tuple

# Ensure local src is in Python path
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)

from audit_logger import AuditLogger, append_history_event, get_wib_timestamp_str
from office_rescue import execute_office_rescue
from process_manager import mitigate_processes, capture_important_apps_snapshot
from gui_countdown import run_countdown_modal
from system_monitor import SystemHealthMonitor
from tray_indicator import SystemTrayIndicator

try:
    from version import BCO_VERSION, BCO_DISPLAY_NAME
except ImportError:
    BCO_VERSION = "1.1.1"
    BCO_DISPLAY_NAME = f"BCO v{BCO_VERSION} (AM5 Sovereign)"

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


_VIRTUAL_ADAPTER_TOKENS = (
    "vethernet",
    "hyper-v",
    "vmware",
    "wsl",
    "cloudflare",
    "warp",
    "wireguard",
    "tailscale",
    "zerotier",
    "loopback",
    "bluetooth",
    "wi-fi direct",
)
SOFTAP_BEACON_SSID = "BCO_MAINS_OK_NO_ROUTER"
VALID_PRESENCE_PROMPT_MODES = ("interactive_corner_prompt", "headless_auto")
VALID_POPUP_POSITIONS = ("bottom_right", "center")
VALID_BROWSER_CLOSE_MODES = ("terminate", "wm_close")


def get_current_desktop_name() -> str:
    """
    Returns the active Win32 Desktop object name for the current thread (e.g., 'Default' or 'exebox-...').
    Returns '' on non-Windows platforms or if unavailable.
    """
    if sys.platform != "win32":
        return ""
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        hdesk = user32.GetThreadDesktop(kernel32.GetCurrentThreadId())
        if not hdesk:
            return ""
        buf = ctypes.create_unicode_buffer(256)
        needed = ctypes.c_uint32()
        # UOI_NAME = 2
        if user32.GetUserObjectInformationW(hdesk, 2, buf, ctypes.sizeof(buf), ctypes.byref(needed)):
            return str(buf.value or "")
    except Exception:
        pass
    return ""


def get_active_physical_ipv4(fallback: str = "127.0.0.1") -> str:
    """Detects the active physical Wi-Fi/LAN IPv4 address while ignoring virtual/VPN adapters."""
    if os.name == "nt":
        try:
            out = subprocess.check_output(
                ["netsh", "interface", "ipv4", "show", "addresses"],
                text=True,
                errors="replace",
                timeout=2,
                creationflags=CREATE_NO_WINDOW,
            )
            current_is_virtual = False
            current_is_loopback = False
            candidates: List[Tuple[int, str]] = []
            for line in out.splitlines():
                stripped = line.strip()
                if not stripped:
                    continue
                lower = stripped.lower()
                if lower.startswith("configuration for interface"):
                    current_is_virtual = any(tok in lower for tok in _VIRTUAL_ADAPTER_TOKENS)
                    current_is_loopback = "loopback" in lower
                    iface_prio = 0 if ("wi-fi" in lower or "ethernet" in lower) else 1
                elif not current_is_virtual and not current_is_loopback and "ip address:" in lower:
                    ip = stripped.split(":", 1)[1].strip()
                    if _is_valid_ipv4(ip) and not ip.startswith("127.") and not ip.startswith("169.254."):
                        candidates.append((iface_prio, ip))
            if candidates:
                candidates.sort(key=lambda item: item[0])
                return candidates[0][1]
        except Exception:
            pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.3)
        s.connect(("192.168.1.1", 80))
        ip = s.getsockname()[0]
        s.close()
        if _is_valid_ipv4(ip):
            return ip
    except Exception:
        pass
    return fallback


def verify_host_authorization(
    allowed_hostnames: Optional[List[str]] = None,
    require_install_marker: bool = False,
    marker_path: str = r"D:\Antigravity\BCO-CONTINGENCY\config\installed_host.json",
) -> Tuple[bool, str]:
    """
    Verifies this machine is authorized to run BCO (e.g. AM5 GOLDENRATIO1618 or an explicitly
    installed desktop registered in installed_host.json).
    """
    current_host = socket.gethostname().strip().upper()
    allowed_norm = {str(h).strip().upper() for h in (allowed_hostnames or []) if str(h).strip()}
    if allowed_norm and current_host not in allowed_norm:
        return False, f"UNAUTHORIZED_HOST:{current_host} not in allowed_hostnames={sorted(allowed_norm)}"

    if require_install_marker:
        if not os.path.exists(marker_path):
            return False, f"UNAUTHORIZED_HOST:Missing install marker {marker_path}"
        try:
            with open(marker_path, "r", encoding="utf-8-sig") as f:
                marker = json.load(f)
            marker_hosts = set()
            if marker.get("installed_hostname"):
                marker_hosts.add(str(marker["installed_hostname"]).strip().upper())
            for item in (marker.get("authorized_hosts") or []):
                if str(item).strip():
                    marker_hosts.add(str(item).strip().upper())
            if current_host not in marker_hosts:
                return False, f"UNAUTHORIZED_HOST:{current_host} not registered in {marker_path}"
        except Exception as exc:
            return False, f"UNAUTHORIZED_HOST:Invalid install marker ({exc})"

    return True, f"AUTHORIZED_HOST:{current_host}"


def _get_virtual_interface_ips() -> set:
    """Returns IPv4 addresses bound to known virtual/VPN adapters so gateway discovery skips them."""
    if os.name != "nt":
        return set()
    virtual_ips = set()
    try:
        out = subprocess.check_output(
            ["netsh", "interface", "ipv4", "show", "addresses"],
            text=True,
            errors="replace",
            timeout=2,
            creationflags=CREATE_NO_WINDOW,
        )
        current_is_virtual = False
        for line in out.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            lower = stripped.lower()
            if lower.startswith("configuration for interface"):
                current_is_virtual = any(tok in lower for tok in _VIRTUAL_ADAPTER_TOKENS)
            elif current_is_virtual and "ip address:" in lower:
                candidate = stripped.split(":", 1)[1].strip()
                if _is_valid_ipv4(candidate):
                    virtual_ips.add(candidate)
    except Exception:
        pass
    return virtual_ips


def discover_default_gateway(fallback: str = "192.168.1.1") -> str:
    """Discovers the active physical LAN/Wi-Fi default gateway IP without creating a console window."""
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
                    candidates.append((metric, gw, iface))
        if candidates:
            if len(candidates) > 1:
                virtual_ips = _get_virtual_interface_ips()
                physical = [c for c in candidates if c[2] not in virtual_ips]
                if physical:
                    candidates = physical
            candidates.sort(key=lambda item: item[0])
            return candidates[0][1]
        for line in out.splitlines():
            c = line.strip()
            if _is_valid_ipv4(c):
                return c
    except Exception:
        pass
    return fallback


LOCAL_CONFIG_FILENAME = "orchestrator_config.local.json"


def apply_local_config_overlay(config: Dict[str, Any], config_path: str) -> List[str]:
    """Merge host-local, gitignored overrides (config/orchestrator_config.local.json) on top of config in place.
    Returns the list of overridden keys (an empty list if the file is missing or invalid)."""
    local_path = os.path.join(os.path.dirname(os.path.abspath(config_path)), LOCAL_CONFIG_FILENAME)
    if not os.path.exists(local_path):
        return []
    try:
        with open(local_path, "r", encoding="utf-8-sig") as f:
            local = json.load(f)
        if not isinstance(local, dict):
            raise ValueError("local override must be a JSON object")
        local = {k: v for k, v in local.items() if not str(k).startswith("_")}
        config.update(local)
        logger.info(f"Applied local config override from {local_path} (keys: {sorted(local.keys())})")
        return sorted(local.keys())
    except Exception as exc:
        logger.warning(f"Ignoring invalid local config override {local_path}: {exc}")
        return []


class _WLAN_GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_uint8 * 8),
    ]


class _WLAN_INTERFACE_INFO(ctypes.Structure):
    _fields_ = [
        ("InterfaceGuid", _WLAN_GUID),
        ("strInterfaceDescription", ctypes.c_wchar * 256),
        ("isState", wintypes.DWORD),
    ]


class _DOT11_SSID(ctypes.Structure):
    _fields_ = [
        ("uSSIDLength", ctypes.c_uint32),
        ("ucSSID", ctypes.c_ubyte * 32),
    ]


class _WLAN_AVAILABLE_NETWORK(ctypes.Structure):
    _fields_ = [
        ("strProfileName", ctypes.c_wchar * 256),
        ("dot11Ssid", _DOT11_SSID),
        ("dot11BssType", ctypes.c_uint32),
        ("uNumberOfBssids", ctypes.c_uint32),
        ("bNetworkConnectable", wintypes.BOOL),
        ("wlanNotConnectableReason", ctypes.c_uint32),
        ("uNumberOfPhyTypes", ctypes.c_uint32),
        ("dot11PhyTypes", ctypes.c_uint32 * 8),
        ("bMorePhyTypes", wintypes.BOOL),
        ("wlanSignalQuality", ctypes.c_uint32),
        ("bSecurityEnabled", wintypes.BOOL),
        ("dot11DefaultAuthAlgorithm", ctypes.c_uint32),
        ("dot11DefaultCipherAlgorithm", ctypes.c_uint32),
        ("dwFlags", wintypes.DWORD),
        ("dwReserved", wintypes.DWORD),
    ]


def _scan_wifi_ssids_netsh(interface_name: str = "Wi-Fi", timeout_sec: float = 3.0) -> Tuple[List[str], Optional[str]]:
    """Fallback SSID scanner using `netsh wlan show networks` with CREATE_NO_WINDOW."""
    if os.name != "nt":
        return [], "UNSUPPORTED_OS"
    try:
        res = subprocess.run(
            ["netsh", "wlan", "show", "networks", f"interface={interface_name}"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout_sec,
            creationflags=CREATE_NO_WINDOW,
        )
        combined = f"{res.stdout}\n{res.stderr}"
        lower = combined.lower()
        if (
            res.returncode != 0
            or "error 5" in lower
            or "access is denied" in lower
            or "location permission" in lower
            or "requires elevation" in lower
        ):
            logger.warning(
                "WLAN_SCAN_ACCESS_DENIED: netsh wlan scan blocked (Error 5 / Windows Location permission required)."
            )
            return [], "WLAN_SCAN_ACCESS_DENIED"
        ssids: List[str] = []
        for match in re.finditer(r"^\s*SSID\s+\d+\s*:\s*(.+)$", res.stdout, re.MULTILINE):
            ssid = match.group(1).strip()
            if ssid and ssid not in ssids:
                ssids.append(ssid)
        return ssids, None
    except Exception as exc:
        logger.debug(f"netsh wlan scan fallback error: {exc}")
        return [], f"NETSH_SCAN_ERROR:{exc}"


def scan_wifi_ssids(
    interface_name: str = "Wi-Fi",
    adapter_hint: str = "RZ616",
    scan_wait_sec: float = 2.2,
) -> Tuple[List[str], Optional[str]]:
    """
    Performs an active Wi-Fi radio scan via native Win32 wlanapi.dll (WlanOpenHandle -> WlanScan ->
    wait 2.0-2.5s -> WlanGetAvailableNetworkList) to avoid stale Windows cache, falling back to
    headless `netsh wlan show networks` if needed. Logs WLAN_SCAN_ACCESS_DENIED explicitly on Error 5.
    """
    if os.name != "nt":
        return [], "UNSUPPORTED_OS"

    access_denied = False
    try:
        wlanapi = ctypes.WinDLL("wlanapi")
        wlanapi.WlanOpenHandle.argtypes = [wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.HANDLE)]
        wlanapi.WlanOpenHandle.restype = wintypes.DWORD
        wlanapi.WlanCloseHandle.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
        wlanapi.WlanCloseHandle.restype = wintypes.DWORD
        wlanapi.WlanFreeMemory.argtypes = [ctypes.c_void_p]
        wlanapi.WlanEnumInterfaces.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        wlanapi.WlanEnumInterfaces.restype = wintypes.DWORD
        wlanapi.WlanScan.argtypes = [wintypes.HANDLE, ctypes.POINTER(_WLAN_GUID), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        wlanapi.WlanScan.restype = wintypes.DWORD
        wlanapi.WlanGetAvailableNetworkList.argtypes = [wintypes.HANDLE, ctypes.POINTER(_WLAN_GUID), wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        wlanapi.WlanGetAvailableNetworkList.restype = wintypes.DWORD

        neg_ver = wintypes.DWORD()
        client_handle = wintypes.HANDLE()
        if wlanapi.WlanOpenHandle(2, None, ctypes.byref(neg_ver), ctypes.byref(client_handle)) == 0:
            iface_list_ptr = ctypes.c_void_p()
            try:
                if wlanapi.WlanEnumInterfaces(client_handle, None, ctypes.byref(iface_list_ptr)) == 0 and iface_list_ptr.value:
                    try:
                        iface_count = ctypes.c_uint32.from_address(iface_list_ptr.value).value
                        selected_guid = None
                        base_addr = iface_list_ptr.value + 8
                        elem_size = ctypes.sizeof(_WLAN_INTERFACE_INFO)
                        for idx in range(iface_count):
                            info = _WLAN_INTERFACE_INFO.from_address(base_addr + idx * elem_size)
                            desc = info.strInterfaceDescription or ""
                            if idx == 0:
                                selected_guid = info.InterfaceGuid
                            if adapter_hint.lower() in desc.lower() or interface_name.lower() in desc.lower():
                                selected_guid = info.InterfaceGuid
                                break

                        if selected_guid is not None:
                            scan_rc = wlanapi.WlanScan(client_handle, ctypes.byref(selected_guid), None, None, None)
                            if scan_rc == 5:
                                access_denied = True
                                logger.warning(
                                    "WLAN_SCAN_ACCESS_DENIED: WlanScan returned Error 5 (Windows Location permission required)."
                                )
                            else:
                                if scan_rc == 0 and scan_wait_sec > 0:
                                    time.sleep(max(0.0, min(3.0, scan_wait_sec)))
                                net_list_ptr = ctypes.c_void_p()
                                list_rc = wlanapi.WlanGetAvailableNetworkList(
                                    client_handle,
                                    ctypes.byref(selected_guid),
                                    0,
                                    None,
                                    ctypes.byref(net_list_ptr),
                                )
                                if list_rc == 5:
                                    access_denied = True
                                    logger.warning(
                                        "WLAN_SCAN_ACCESS_DENIED: WlanGetAvailableNetworkList returned Error 5."
                                    )
                                elif list_rc == 0 and net_list_ptr.value:
                                    try:
                                        net_count = ctypes.c_uint32.from_address(net_list_ptr.value).value
                                        net_base = net_list_ptr.value + 8
                                        net_size = ctypes.sizeof(_WLAN_AVAILABLE_NETWORK)
                                        ssids: List[str] = []
                                        for i in range(net_count):
                                            entry = _WLAN_AVAILABLE_NETWORK.from_address(net_base + i * net_size)
                                            ssid_len = min(int(entry.dot11Ssid.uSSIDLength), 32)
                                            if ssid_len > 0:
                                                raw_bytes = bytes(entry.dot11Ssid.ucSSID[:ssid_len])
                                                ssid_name = raw_bytes.decode("utf-8", errors="replace").strip("\x00").strip()
                                                if ssid_name and ssid_name not in ssids:
                                                    ssids.append(ssid_name)
                                        return ssids, None
                                    finally:
                                        wlanapi.WlanFreeMemory(net_list_ptr)
                    finally:
                        wlanapi.WlanFreeMemory(iface_list_ptr)
            finally:
                wlanapi.WlanCloseHandle(client_handle, None)
    except Exception as exc:
        logger.debug(f"Native wlanapi.dll scan failed ({exc}); falling back to netsh.")

    ssids, fallback_err = _scan_wifi_ssids_netsh(interface_name=interface_name)
    if fallback_err is None:
        return ssids, None
    if access_denied:
        return [], "WLAN_SCAN_ACCESS_DENIED"
    return ssids, fallback_err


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
    def __init__(self, config_path: str = r"D:\Antigravity\BCO-CONTINGENCY\config\orchestrator_config.json"):
        self.config_path = config_path
        self.config_local_override_keys: List[str] = []
        self.config = self._load_config()

        self.dry_run = bool(self.config.get("dry_run", True))
        self.enable_os_shutdown = bool(self.config.get("enable_os_shutdown", False))
        raw_allowed = self.config.get("allowed_hostnames", [])
        self.allowed_hostnames: List[str] = [str(h).strip().upper() for h in raw_allowed if str(h).strip()] if isinstance(raw_allowed, list) else []
        self.require_install_marker = bool(self.config.get("require_install_marker", False))
        self.auto_scan_on_startup = bool(self.config.get("auto_scan_on_startup", True))
        self.browser_grace_sec = max(0.0, float(self.config.get("browser_grace_period_seconds", 4.0)))
        raw_browser_mode = str(self.config.get("browser_close_mode", "terminate")).strip().lower()
        if raw_browser_mode not in VALID_BROWSER_CLOSE_MODES:
            logger.warning(
                f"Invalid browser_close_mode '{raw_browser_mode}' in config; falling back to 'terminate'."
            )
            raw_browser_mode = "terminate"
        self.browser_close_mode = raw_browser_mode
        self.render_grace_sec = max(0.0, float(self.config.get("render_grace_period_seconds", 4.5)))
        self.install_marker_path = os.path.join(os.path.dirname(os.path.abspath(self.config_path)), "installed_host.json")
        self.local_ip = get_active_physical_ipv4()
        self.udp_port = int(self.config.get("udp_port", 50505))
        raw_gw = str(self.config.get("gateway_ip", "auto")).strip()
        self.gateway_ip = discover_default_gateway() if raw_gw.lower() in ("", "auto") else raw_gw
        self.heartbeat_timeout_sec = float(self.config.get("heartbeat_timeout_ms", 750)) / 1000.0
        self.startup_grace_sec = float(self.config.get("startup_grace_seconds", 15.0))
        self.require_heartbeat_to_arm = bool(self.config.get("require_heartbeat_to_arm", True))
        self.sentry_wait_alert_sec = max(0.0, float(self.config.get("sentry_wait_alert_seconds", 60.0)))
        self.sentry_wait_alert_cooldown_sec = max(
            0.0, float(self.config.get("sentry_wait_alert_cooldown_seconds", 600.0))
        )
        self.sentry_wait_alert_max_repeats = 3
        self.abort_cooldown_sec = float(self.config.get("abort_cooldown_seconds", 300.0))
        self.countdown_seconds = int(self.config.get("countdown_seconds", 15))
        raw_prompt_mode = str(self.config.get("presence_prompt_mode", "interactive_corner_prompt")).strip().lower()
        if raw_prompt_mode not in VALID_PRESENCE_PROMPT_MODES:
            logger.warning(
                f"Invalid presence_prompt_mode '{raw_prompt_mode}' in config; falling back to 'interactive_corner_prompt'."
            )
            raw_prompt_mode = "interactive_corner_prompt"
        self.presence_prompt_mode = raw_prompt_mode

        raw_popup_pos = str(self.config.get("popup_position", "bottom_right")).strip().lower()
        if raw_popup_pos not in VALID_POPUP_POSITIONS:
            logger.warning(
                f"Invalid popup_position '{raw_popup_pos}' in config; falling back to 'bottom_right'."
            )
            raw_popup_pos = "bottom_right"
        self.popup_position = raw_popup_pos
        self.wake_display_on_countdown = bool(self.config.get("wake_display_on_countdown", True))

        self.disconnect_verify_sec = float(self.config.get("disconnect_verify_seconds", 3.0))
        self.fast_path_verify_sec = float(self.config.get("fast_path_verify_seconds", 0.4))
        self.post_mitigation_flush_sec = max(0.0, float(self.config.get("post_mitigation_flush_seconds", 2.0)))
        self.allow_path_c_trigger = bool(self.config.get("allow_path_c_trigger", True))
        self.auto_cancel_countdown_on_recovery = bool(self.config.get("auto_cancel_countdown_on_recovery", True))
        self.redact_browser_window_titles = bool(self.config.get("redact_browser_window_titles", True))
        self.history_log_max_bytes = max(
            0, int(self.config.get("history_log_max_bytes", 5 * 1024 * 1024))
        )
        self.resume_grace_sec = max(0.0, float(self.config.get("resume_grace_seconds", 30.0)))
        self.sleep_clock_jump_threshold_sec = max(
            1.0, float(self.config.get("sleep_clock_jump_threshold_seconds", 5.0))
        )
        self.pre_sleep_office_save = bool(self.config.get("pre_sleep_office_save", True))
        self.auto_rearm_on_non_shutdown = bool(self.config.get("auto_rearm_on_non_shutdown", False))
        self.auto_reset_cooldown_on_stable_heartbeat = bool(
            self.config.get("auto_reset_cooldown_on_stable_heartbeat", True)
        )
        self.stable_recovery_heartbeats_required = max(
            1, int(self.config.get("stable_recovery_heartbeats_required", 6))
        )
        self.countdown_recovery_heartbeats_required = max(
            1, int(self.config.get("countdown_recovery_heartbeats_required", 3))
        )
        self.enable_tray_icon = bool(self.config.get("enable_tray_icon", True))
        self.backup_dir = str(self.config.get("backup_dir", r"C:\Contingency_Backup"))

        self.running = False
        self.start_time = time.perf_counter()
        self.last_heartbeat_time = self.start_time
        self.abort_cooldown_until = 0.0
        self.verify_backoff_until = 0.0
        self.system_suspended: bool = False
        self.suspend_started_epoch: float = 0.0
        self.suspend_started_perf: float = 0.0
        self.resume_grace_until: float = 0.0
        self.last_resume_wib: str = ""
        self.last_sleep_duration_sec: float = 0.0
        self._last_resume_handled_perf: float = -999.0
        self._post_resume_healthy_streak: int = 0
        self.first_heartbeat_received = False
        self.last_sentry_reset_reason: str = ""
        self._waiting_sentry_since_mono: float = time.monotonic()
        self._sentry_wait_alert_active: bool = False
        self._last_sentry_wait_alert_mono: float = -1e9
        self._sentry_wait_alert_count: int = 0
        self.gateway_online = True
        self.contingency_triggered = False
        self.contingency_state = "WAITING_FOR_SENTRY" if self.require_heartbeat_to_arm else "IDLE / ARMED"
        self.trigger_reason = ""
        self.last_verification_summary: Dict[str, Any] = {}
        self.pipeline_lock = threading.Lock()
        self._state_write_lock = threading.Lock()
        self._pending_fast_path_reason: Optional[str] = None
        self._awaiting_rearm: bool = False
        self._healthy_recovery_streak: int = 0
        self._in_countdown: bool = False
        self._countdown_recovery_streak: int = 0
        self._wakeup_event = threading.Event()
        self.log_dir = os.path.join(self.backup_dir, "Logs")
        self.live_state_path = os.path.join(self.log_dir, "bco_live_state.json")
        self.stop_flag_path = os.path.join(self.log_dir, "bco_stop.flag")
        self.pid_file_path = os.path.join(self.log_dir, "bco_daemon.pid")
        self.recovery_state_path = os.path.join(self.log_dir, "bco_last_session_recovery.json")
        self.history_log_path = os.path.join(self.log_dir, "bco_history.log")
        self.history_jsonl_path = os.path.join(self.log_dir, "bco_history.jsonl")
        self.launch_mode = "AUTO_RUN_STARTUP" if ("--autorun" in sys.argv) else "MANUAL_START"
        self._manual_os_shutdown_recorded = False
        self.last_auto_scan_summary: Dict[str, Any] = {}
        self.last_telemetry: Dict[str, Any] = {}

        self.log_file_path = configure_file_logging(self.log_dir)
        drive_root = os.path.splitdrive(os.path.abspath(self.backup_dir))[0] + "\\"
        self.system_monitor = SystemHealthMonitor(backup_drive=drive_root if len(drive_root) >= 2 else "C:\\")
        self._tray: Optional[SystemTrayIndicator] = None
        self.auditor = AuditLogger(
            log_dir=self.log_dir,
            dry_run=self.dry_run,
            max_log_bytes=self.history_log_max_bytes,
        )

    def _record_history(
        self,
        event_type: str,
        summary: str,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Best-effort append to unified persistent machine lifecycle/trigger ledger."""
        try:
            append_history_event(
                log_dir=self.log_dir,
                event_type=event_type,
                summary=summary,
                details=details,
                host_name=socket.gethostname().strip().upper(),
                max_bytes=self.history_log_max_bytes,
            )
        except Exception as exc:
            logger.debug(f"Could not write history event ({event_type}): {exc}")

    def _handle_manual_os_shutdown(self, source: str = "WM_QUERYENDSESSION") -> None:
        """Record manual Windows shutdown/restart/logoff and release daemon cleanly."""
        if self.contingency_state == "SHUTDOWN_EXECUTING":
            logger.info(
                f"Ignoring OS shutdown signal ({source}) because BCO itself is executing contingency shutdown."
            )
            self.running = False
            self._wakeup_event.set()
            return
        if not self._manual_os_shutdown_recorded:
            self._manual_os_shutdown_recorded = True
            health = self.system_monitor.sample()
            logger.warning(
                f"MANUAL OS SHUTDOWN DETECTED via {source}! Recording lifecycle event and halting daemon cleanly."
            )
            self._record_history(
                "MANUAL_OS_SHUTDOWN_DETECTED",
                f"Windows manual shutdown/logoff detected via {source}",
                {
                    "source": source,
                    "active_time_hms": health.get("active_time_hms", "00:00:00"),
                    "contingency_state": self.contingency_state,
                    "sentry_connected": self.first_heartbeat_received,
                },
            )
        self.contingency_state = "MANUAL_OS_SHUTDOWN"
        self.running = False
        self._wakeup_event.set()
        self._write_live_state()

    def _flush_log_handlers(self) -> None:
        """Flushes managed BCO and root logging handlers to disk cleanly."""
        for lg_name in ("BCO", ""):
            for h in list(logging.getLogger(lg_name).handlers):
                try:
                    h.flush()
                except Exception:
                    pass

    def detect_sleep_clock_jump(
        self,
        prev_perf: float,
        now_perf: float,
        prev_epoch: float,
        now_epoch: float,
    ) -> Optional[float]:
        """Detects a sudden monotonic or wall-clock jump indicative of S3/hibernate sleep resume."""
        max_delta = max(max(0.0, now_perf - prev_perf), max(0.0, now_epoch - prev_epoch))
        if max_delta >= self.sleep_clock_jump_threshold_sec:
            return round(max_delta, 2)
        return None

    def _handle_system_suspend(self, source: str = "WM_POWERBROADCAST:PBT_APMSUSPEND") -> Dict[str, Any]:
        """Handles Windows S3 sleep transition with non-destructive bounded Office auto-save."""
        if self.contingency_state == "SHUTDOWN_EXECUTING" or self.system_suspended:
            return {"skipped": True}

        with self.pipeline_lock:
            self.system_suspended = True
            self.suspend_started_epoch = time.time()
            self.suspend_started_perf = time.perf_counter()
            self._pending_fast_path_reason = None
            if not self.contingency_triggered:
                self.contingency_state = "SLEEP_SUSPENDED"

        pre_sleep_docs_saved = 0
        pre_sleep_save_timed_out = False
        if self.pre_sleep_office_save and not self.contingency_triggered:
            save_box: Dict[str, Any] = {}

            def _pre_sleep_save_worker():
                try:
                    summary = execute_office_rescue(
                        backup_dir=self.backup_dir,
                        dry_run=self.dry_run,
                        close_apps=False,
                    )
                    save_box["saved"] = int((summary or {}).get("total_documents_saved", 0))
                except Exception as exc:
                    logger.debug(f"Pre-sleep Office save skipped/error: {exc}")

            t_save = threading.Thread(target=_pre_sleep_save_worker, daemon=True)
            t_save.start()
            t_save.join(timeout=1.5)
            if t_save.is_alive():
                pre_sleep_save_timed_out = True
                logger.warning("Pre-sleep Office auto-save exceeded 1.5s budget; proceeding to OS sleep safely.")
            pre_sleep_docs_saved = int(save_box.get("saved", 0))

        logger.info(
            f"SYSTEM SLEEP DETECTED ({source}): pausing blackout timeout monitoring "
            f"(pre_sleep_docs_saved={pre_sleep_docs_saved}, timed_out={pre_sleep_save_timed_out})."
        )
        self._record_history(
            "SYSTEM_SLEEP_SUSPEND",
            f"Windows entering Sleep/Suspend ({source})",
            {
                "source": source,
                "pre_sleep_office_save": self.pre_sleep_office_save,
                "pre_sleep_docs_saved": pre_sleep_docs_saved,
                "pre_sleep_save_timed_out": pre_sleep_save_timed_out,
                "dry_run": self.dry_run,
            },
        )
        self._write_live_state()
        self._flush_log_handlers()
        return {
            "skipped": False,
            "pre_sleep_docs_saved": pre_sleep_docs_saved,
            "timed_out": pre_sleep_save_timed_out,
        }

    def _handle_system_resume(
        self,
        source: str = "WM_POWERBROADCAST:PBT_APMRESUMEAUTOMATIC",
        jump_sec: Optional[float] = None,
    ) -> bool:
        """Handles Windows sleep wake-up and activates a post-resume Wi-Fi/ESP32 grace period."""
        now = time.perf_counter()
        now_epoch = time.time()
        if (not self.system_suspended) and (now - self._last_resume_handled_perf) < 3.0:
            logger.debug(f"Deduplicated duplicate resume event ({source}).")
            return False

        if self.suspend_started_epoch > 0:
            sleep_duration = round(max(0.0, now_epoch - self.suspend_started_epoch), 1)
        elif jump_sec is not None:
            sleep_duration = round(max(0.0, float(jump_sec)), 1)
        else:
            sleep_duration = 0.0

        with self.pipeline_lock:
            self.system_suspended = False
            self.suspend_started_epoch = 0.0
            self.suspend_started_perf = 0.0
            self._last_resume_handled_perf = now
            self.last_sleep_duration_sec = sleep_duration
            self.last_resume_wib = get_wib_timestamp_str()
            self.last_heartbeat_time = now
            self.resume_grace_until = now + self.resume_grace_sec
            self._pending_fast_path_reason = None
            self._post_resume_healthy_streak = 0
            if not self.contingency_triggered:
                self.contingency_state = "POST_RESUME_GRACE"
            if not self.first_heartbeat_received:
                self._reset_waiting_sentry_watchdog()

        logger.info(
            f"SYSTEM RESUME DETECTED ({source}): sleep_duration={sleep_duration}s | "
            f"Post-resume grace active for {self.resume_grace_sec:.1f}s."
        )
        self._record_history(
            "SYSTEM_SLEEP_RESUME",
            f"Windows resumed from Sleep ({source}, duration={sleep_duration}s)",
            {
                "source": source,
                "sleep_duration_sec": sleep_duration,
                "resume_grace_seconds": self.resume_grace_sec,
            },
        )
        if self.running:
            def _refresh_net_bg():
                try:
                    self.local_ip = get_active_physical_ipv4()
                    raw_gw = str(self.config.get("gateway_ip", "auto")).strip()
                    if raw_gw.lower() in ("", "auto"):
                        self.gateway_ip = discover_default_gateway()
                except Exception:
                    pass
            threading.Thread(target=_refresh_net_bg, daemon=True).start()

        self._write_live_state()
        self._wakeup_event.set()
        return True

    def _load_config(self) -> Dict[str, Any]:
        default_config = {
            "dry_run": True,
            "enable_os_shutdown": False,
            "allowed_hostnames": [],
            "require_install_marker": False,
            "auto_scan_on_startup": True,
            "auto_rearm_on_non_shutdown": False,
            "auto_reset_cooldown_on_stable_heartbeat": True,
            "stable_recovery_heartbeats_required": 6,
            "countdown_recovery_heartbeats_required": 3,
            "browser_close_mode": "terminate",
            "browser_grace_period_seconds": 4.0,
            "render_grace_period_seconds": 4.5,
            "udp_port": 50505,
            "gateway_ip": "auto",
            "heartbeat_timeout_ms": 750,
            "startup_grace_seconds": 15,
            "require_heartbeat_to_arm": True,
            "sentry_wait_alert_seconds": 60.0,
            "sentry_wait_alert_cooldown_seconds": 600.0,
            "abort_cooldown_seconds": 300,
            "countdown_seconds": 15,
            "presence_prompt_mode": "interactive_corner_prompt",
            "popup_position": "bottom_right",
            "wake_display_on_countdown": True,
            "disconnect_verify_seconds": 3.0,
            "fast_path_verify_seconds": 0.4,
            "post_mitigation_flush_seconds": 2.0,
            "allow_path_c_trigger": True,
            "auto_cancel_countdown_on_recovery": True,
            "redact_browser_window_titles": True,
            "history_log_max_bytes": 5 * 1024 * 1024,
            "resume_grace_seconds": 30.0,
            "sleep_clock_jump_threshold_seconds": 5.0,
            "pre_sleep_office_save": True,
            "enable_tray_icon": True,
            "backup_dir": r"C:\Contingency_Backup",
        }
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, "r", encoding="utf-8-sig") as f:
                    loaded = json.load(f)
                    default_config.update(loaded)
                logger.info(f"Loaded orchestrator configuration from: {self.config_path}")
            except Exception as e:
                logger.error(f"Failed to load config: {e}. Using defaults.")
        self.config_local_override_keys = apply_local_config_overlay(default_config, self.config_path)
        return default_config

    def build_live_snapshot(self, sentry_ip: str = "", payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Builds an up-to-date snapshot including telemetry, Active Time, and Desktop health."""
        if payload:
            self.last_telemetry = payload
        v_sense = float(self.last_telemetry.get("v_sense", 0.0))
        hb_age = round(max(0.0, time.perf_counter() - self.last_heartbeat_time), 3) if self.first_heartbeat_received else -1.0
        wait_elapsed = (
            round(max(0.0, time.monotonic() - self._waiting_sentry_since_mono), 1)
            if not self.first_heartbeat_received
            else 0.0
        )
        health = self.system_monitor.sample()
        return {
            "bco_version": BCO_VERSION,
            "config_local_override_active": bool(self.config_local_override_keys),
            "timestamp_epoch": time.time(),
            "daemon_pid": os.getpid(),
            "udp_port": self.udp_port,
            "sentry_connected": self.first_heartbeat_received,
            "sentry_wait_elapsed_sec": wait_elapsed,
            "sentry_wait_alert_active": bool(self._sentry_wait_alert_active and not self.first_heartbeat_received),
            "sentry_reset_reason": self.last_sentry_reset_reason,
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
            "enable_os_shutdown": self.enable_os_shutdown,
            "browser_close_mode": self.browser_close_mode,
            "countdown_seconds": self.countdown_seconds,
            "wake_display_on_countdown": self.wake_display_on_countdown,
            "countdown_recovery_heartbeats_required": self.countdown_recovery_heartbeats_required,
            "system_suspended": self.system_suspended,
            "in_resume_grace": time.perf_counter() < self.resume_grace_until,
            "resume_grace_remaining_sec": round(max(0.0, self.resume_grace_until - time.perf_counter()), 1),
            "last_resume_wib": self.last_resume_wib,
            "last_sleep_duration_sec": self.last_sleep_duration_sec,
            "active_time_sec": health["active_time_sec"],
            "active_time_hms": health["active_time_hms"],
            "desktop_condition": health["desktop_condition"],
            "system_health": health,
            "last_verification": self.last_verification_summary,
            "host_name": socket.gethostname().strip().upper(),
            "local_ip": self.local_ip,
            "auto_scan": self.last_auto_scan_summary,
        }

    def run_startup_auto_scan(self) -> Dict[str, Any]:
        """
        Startup Auto-Detect & Auto-Scan:
        1. Refreshes active physical IPv4 and physical gateway (excluding virtual adapters).
        2. Probes last known ESP32 Sentry IP (from bco_live_state.json) immediately on boot.
        3. Audits bco_last_session_recovery.json for unacknowledged blackout recovery info.
        """
        self.local_ip = get_active_physical_ipv4()
        raw_gw = str(self.config.get("gateway_ip", "auto")).strip()
        if raw_gw.lower() in ("", "auto"):
            self.gateway_ip = discover_default_gateway()
        self.gateway_online = self._probe_gateway_active()

        last_known_sentry_ip = ""
        if os.path.exists(self.live_state_path):
            try:
                with open(self.live_state_path, "r", encoding="utf-8-sig") as f:
                    prev_state = json.load(f)
                cand_ip = str(prev_state.get("sentry_ip", "")).strip()
                if _is_valid_ipv4(cand_ip) and not cand_ip.startswith("127."):
                    last_known_sentry_ip = cand_ip
            except Exception:
                pass

        sentry_icmp_online = self._probe_host_icmp(last_known_sentry_ip) if last_known_sentry_ip else False
        apps_snap = capture_important_apps_snapshot(redact_browser_titles=self.redact_browser_window_titles)

        recovery_found = False
        recovery_summary: Dict[str, Any] = {}
        if os.path.exists(self.recovery_state_path):
            try:
                with open(self.recovery_state_path, "r", encoding="utf-8-sig") as f:
                    rec = json.load(f)
                if not rec.get("acknowledged", True):
                    recovery_found = True
                    saved_docs = rec.get("saved_documents") or []
                    pre_apps = (rec.get("pre_mitigation_snapshot") or {}).get("apps") or []
                    active_names = [a.get("name") for a in pre_apps if a.get("name")]
                    logger.warning(
                        f"[POST-BOOT RECOVERY] Previous contingency session '{rec.get('session_id')}' "
                        f"at {rec.get('timestamp_wib')} detected! SavedDocs={len(saved_docs)} {saved_docs[:5]} | "
                        f"Pre-Shutdown Important Apps={active_names[:8]}"
                    )
                    if self._tray:
                        self._tray.notify(
                            "BCO: Pemulihan Pasca-Blackout",
                            f"Sesi {rec.get('timestamp_wib')}: {len(saved_docs)} dokumen tersimpan; {len(active_names)} aplikasi penting tercatat.",
                            is_warning=False,
                        )
                    rec["acknowledged"] = True
                    rec["acknowledged_at_wib"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S WIB")
                    tmp_rec = self.recovery_state_path + ".tmp"
                    with open(tmp_rec, "w", encoding="utf-8") as wf:
                        json.dump(rec, wf, indent=2, ensure_ascii=False)
                    os.replace(tmp_rec, self.recovery_state_path)
                    recovery_summary = {
                        "session_id": rec.get("session_id"),
                        "timestamp_wib": rec.get("timestamp_wib"),
                        "saved_documents": saved_docs,
                        "pre_important_apps": active_names,
                    }
                    self._record_history(
                        "POST_BOOT_RECOVERY_REPORT",
                        f"Recovered prior BCO session '{rec.get('session_id')}' ({len(saved_docs)} docs, {len(active_names)} apps)",
                        recovery_summary,
                    )
            except Exception as exc:
                logger.debug(f"Could not process recovery state file: {exc}")

        scan_summary = {
            "scanned_at_wib": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S WIB"),
            "host_name": socket.gethostname().strip().upper(),
            "local_ip": self.local_ip,
            "gateway_ip": self.gateway_ip,
            "gateway_online": self.gateway_online,
            "last_known_sentry_ip": last_known_sentry_ip,
            "sentry_icmp_reachable": sentry_icmp_online,
            "monitored_apps_count": apps_snap.get("total_monitored_apps", 0),
            "active_render_workloads": apps_snap.get("active_render_workloads", []),
            "post_boot_recovery_detected": recovery_found,
            "post_boot_recovery": recovery_summary,
        }
        self.last_auto_scan_summary = scan_summary
        logger.info(
            f"[AUTO-SCAN] Host={scan_summary['host_name']} ({self.local_ip}) | GW={self.gateway_ip} "
            f"({'UP' if self.gateway_online else 'DOWN'}) | LastSentry={last_known_sentry_ip or 'N/A'} "
            f"(ICMP={'UP' if sentry_icmp_online else 'N/A'}) | ImportantApps={scan_summary['monitored_apps_count']} "
            f"| Renders={scan_summary['active_render_workloads']}"
        )
        return scan_summary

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
                        if str(payload.get("cmd", "")).upper() == "BCO_ACK":
                            continue
                        status_str = str(payload.get("status", "")).upper()
                        grid_state = payload.get("grid_state")

                        if status_str == "MAINS_FAIL" or grid_state == 0:
                            self._healthy_recovery_streak = 0
                            self._countdown_recovery_streak = 0
                            self._write_live_state(
                                sentry_ip=addr[0],
                                payload={**payload, "sentry_ip": addr[0], "grid_state": 0, "status": "MAINS_FAIL"},
                            )
                            now = time.perf_counter()
                            in_sleep_guard = self.system_suspended or ((now - self._last_resume_handled_perf) < 2.0)
                            with self.pipeline_lock:
                                in_cooldown = now < self.abort_cooldown_until
                                awaiting_rearm = self._awaiting_rearm
                                already_active = self.contingency_triggered or (self._pending_fast_path_reason is not None)
                                should_queue = (not in_cooldown) and (not already_active) and (not awaiting_rearm) and (not in_sleep_guard)
                                if should_queue:
                                    self._pending_fast_path_reason = "FAST_PATH_MAINS_FAIL_PACKET"
                            if should_queue:
                                logger.critical(f"PATH A CANDIDATE: Fast-Path MAINS_FAIL packet from {addr}: {payload}")
                                self._wakeup_event.set()
                            elif in_sleep_guard:
                                logger.debug(f"Suppressed Path A MAINS_FAIL packet from {addr} during sleep/resume guard.")
                            elif awaiting_rearm:
                                logger.debug(f"Suppressed trailing MAINS_FAIL packet from {addr} while awaiting ESP32 re-arm.")
                            elif in_cooldown:
                                logger.debug(f"Suppressed Path A MAINS_FAIL packet from {addr} during abort cooldown.")
                        else:
                            # Routine healthy heartbeat datagram received
                            if self.system_suspended:
                                self._handle_system_resume(source="UDP_HEARTBEAT_AFTER_SUSPEND")
                            now_hb = time.perf_counter()
                            in_abort_cooldown = (
                                self.auto_reset_cooldown_on_stable_heartbeat
                                and now_hb < self.abort_cooldown_until
                            )

                            if (
                                not self._awaiting_rearm
                                and not in_abort_cooldown
                                and not self.contingency_triggered
                                and (now_hb < self.resume_grace_until or self.contingency_state.startswith("POST_RESUME_GRACE"))
                            ):
                                self.last_heartbeat_time = now_hb
                                self.first_heartbeat_received = True
                                self._post_resume_healthy_streak += 1
                                if self._post_resume_healthy_streak >= self.countdown_recovery_heartbeats_required:
                                    with self.pipeline_lock:
                                        self.resume_grace_until = 0.0
                                        self._post_resume_healthy_streak = 0
                                        self.contingency_state = "IDLE / ARMED"
                                    logger.info(
                                        f"Post-resume stabilization complete ({self.countdown_recovery_heartbeats_required} healthy packets from {addr[0]}) -> IDLE / ARMED."
                                    )
                                    self._send_udp_ack(sock, addr[0])
                                else:
                                    self.contingency_state = (
                                        f"POST_RESUME_GRACE ({self._post_resume_healthy_streak}/"
                                        f"{self.countdown_recovery_heartbeats_required})"
                                    )
                                self._write_live_state(
                                    sentry_ip=addr[0],
                                    payload={**payload, "sentry_ip": addr[0], "status": "HEALTHY"},
                                )
                                continue

                            if self._awaiting_rearm or in_abort_cooldown:
                                self._healthy_recovery_streak += 1
                                is_rearm = self._awaiting_rearm
                                if self._healthy_recovery_streak < self.stable_recovery_heartbeats_required:
                                    self.last_heartbeat_time = now_hb
                                    phase_label = "REARMING" if is_rearm else "COOLDOWN_RECOVERY"
                                    self.contingency_state = (
                                        f"WAITING_FOR_SENTRY ({phase_label} {self._healthy_recovery_streak}/"
                                        f"{self.stable_recovery_heartbeats_required})"
                                    )
                                    self._write_live_state(
                                        sentry_ip=addr[0],
                                        payload={**payload, "sentry_ip": addr[0], "status": "HEALTHY"},
                                    )
                                    continue

                                with self.pipeline_lock:
                                    self._awaiting_rearm = False
                                    self.abort_cooldown_until = 0.0
                                    self.verify_backoff_until = 0.0
                                    self.contingency_state = "IDLE / ARMED"
                                self.last_heartbeat_time = now_hb
                                self.first_heartbeat_received = True
                                self._healthy_recovery_streak = 0
                                self._reset_waiting_sentry_watchdog()

                                rearm_reason = (
                                    "AUTO_REARM_AFTER_NON_SHUTDOWN"
                                    if is_rearm
                                    else "COOLDOWN_CLEARED_ON_STABLE_RECOVERY"
                                )
                                logger.info(
                                    f"ESP32-C3 Sentry RE-ARMED from {addr[0]} "
                                    f"({rearm_reason}, {self.stable_recovery_heartbeats_required} stable packets) -> IDLE / ARMED."
                                )
                                rearm_details = {
                                    "reason": rearm_reason,
                                    "sentry_ip": addr[0],
                                    "v_sense": payload.get("v_sense"),
                                    "rssi": payload.get("rssi"),
                                    "seq": payload.get("seq"),
                                }
                                if payload.get("reset_reason"):
                                    rearm_details["reset_reason"] = str(payload.get("reset_reason"))
                                self._record_history(
                                    "SENTRY_REARMED",
                                    f"ESP32-C3 Sentry re-armed from {addr[0]} ({rearm_reason})",
                                    rearm_details,
                                )
                                self._send_udp_ack(sock, addr[0])
                                if self._tray:
                                    tray_title = (
                                        "BCO: Sensor Terdeteksi Kembali"
                                        if is_rearm
                                        else "BCO: Cooldown Direset (Listrik Stabil)"
                                    )
                                    self._tray.notify(
                                        tray_title,
                                        f"ESP32 ({addr[0]}) stabil -> Sistem SIAGA.",
                                        is_warning=False,
                                    )
                                self._write_live_state(
                                    sentry_ip=addr[0],
                                    payload={**payload, "sentry_ip": addr[0], "status": "HEALTHY"},
                                )
                                continue

                            was_unarmed = not self.first_heartbeat_received
                            was_wait_alert = self._sentry_wait_alert_active
                            waited_sec = round(max(0.0, time.monotonic() - self._waiting_sentry_since_mono), 1)
                            prev_alert_count = self._sentry_wait_alert_count
                            reset_reason = payload.get("reset_reason")
                            if reset_reason:
                                self.last_sentry_reset_reason = str(reset_reason)
                            self.last_telemetry = {**payload, "sentry_ip": addr[0], "status": "HEALTHY"}
                            self.last_heartbeat_time = now_hb
                            if self._in_countdown:
                                self._countdown_recovery_streak += 1
                                logger.info(
                                    f"Countdown recovery heartbeat {self._countdown_recovery_streak}/"
                                    f"{self.countdown_recovery_heartbeats_required} from {addr[0]}"
                                )
                            if not self.contingency_triggered and self.contingency_state in (
                                "WAITING_FOR_SENTRY",
                                "SENTRY_DISCONNECTED (GATEWAY_OK)",
                                "SENTRY_DEGRADED (UDP_DROP)",
                                "ROUTER_DOWN (MAINS_OK)",
                                "DISARMED_COOLDOWN",
                            ):
                                self.contingency_state = "IDLE / ARMED"
                            if was_unarmed:
                                self._reset_waiting_sentry_watchdog()
                                reset_note = f", reset={reset_reason}" if reset_reason else ""
                                logger.info(
                                    f"ESP32-C3 Sentry connected from {addr[0]} "
                                    f"(v_sense={payload.get('v_sense')}V, rssi={payload.get('rssi')}dBm{reset_note}) -> ARMED."
                                )
                                armed_details: Dict[str, Any] = {
                                    "sentry_ip": addr[0],
                                    "v_sense": payload.get("v_sense"),
                                    "rssi": payload.get("rssi"),
                                    "seq": payload.get("seq"),
                                }
                                if reset_reason:
                                    armed_details["reset_reason"] = str(reset_reason)
                                if was_wait_alert:
                                    armed_details["wait_alert_resolved"] = True
                                    armed_details["waited_sec"] = waited_sec
                                self._record_history(
                                    "SENTRY_ARMED",
                                    f"ESP32-C3 Sentry connected from {addr[0]}",
                                    armed_details,
                                )
                                if was_wait_alert:
                                    resolved_details: Dict[str, Any] = {
                                        "sentry_ip": addr[0],
                                        "waited_sec": waited_sec,
                                        "alert_count": prev_alert_count,
                                    }
                                    if reset_reason:
                                        resolved_details["reset_reason"] = str(reset_reason)
                                    self._record_history(
                                        "SENTRY_WAIT_RESOLVED",
                                        f"ESP32-C3 Sentry connected after {waited_sec:.1f}s wait -> ARMED",
                                        resolved_details,
                                    )
                                    if self._tray:
                                        self._tray.notify(
                                            "BCO: Sensor Terhubung — SIAGA PENUH",
                                            f"ESP32 ({addr[0]}) aktif setelah menunggu {waited_sec:.0f}s. Proteksi ARMED.",
                                            is_warning=False,
                                        )
                                self._send_udp_ack(sock, addr[0])
                            self.first_heartbeat_received = True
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

    def _send_udp_ack(self, sock: socket.socket, target_ip: str) -> None:
        """Best-effort BCO_ACK UDP reply informing ESP32 Sentry of AM5 IP."""
        try:
            ack_msg = json.dumps({
                "cmd": "BCO_ACK",
                "host": socket.gethostname().strip().upper(),
                "desktop_ip": self.local_ip,
            }).encode("utf-8")
            sock.sendto(ack_msg, (target_ip, self.udp_port))
        except Exception:
            pass

    def _probe_gateway_active(self) -> bool:
        """Actively tests gateway reachability via TCP + native Win32 ICMP (zero subprocess)."""
        return probe_host_reachable(self.gateway_ip, check_tcp=True, timeout_ms=200)

    def _probe_host_icmp(self, ip: str) -> bool:
        """Actively tests a peer host (e.g., ESP32 Sentry) via native ICMP only."""
        if not _is_valid_ipv4(ip) or ip.startswith("127."):
            return False
        return probe_host_reachable(ip, check_tcp=False, timeout_ms=200)

    def _scan_wifi_ssids(self) -> Tuple[List[str], Optional[str]]:
        """Scans surrounding Wi-Fi SSIDs via active radio scan (wlanapi.dll -> netsh fallback)."""
        return scan_wifi_ssids(interface_name="Wi-Fi", adapter_hint="RZ616", scan_wait_sec=2.2)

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
        self._record_history(
            "MANUAL_DAEMON_STOP",
            f"Daemon stopped manually ({reason})",
            {"reason": reason, "contingency_state": self.contingency_state},
        )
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

    def _reset_waiting_sentry_watchdog(self, now_mono: Optional[float] = None) -> None:
        """Resets monotonic watchdog timers for the WAITING_FOR_SENTRY episode."""
        self._waiting_sentry_since_mono = time.monotonic() if now_mono is None else float(now_mono)
        self._sentry_wait_alert_active = False
        self._last_sentry_wait_alert_mono = -1e9
        self._sentry_wait_alert_count = 0

    def evaluate_waiting_sentry_watchdog(self, now_mono: Optional[float] = None) -> Optional[str]:
        """
        Evaluates how long the daemon has remained unarmed in WAITING_FOR_SENTRY using
        time.monotonic() (immune to NTP wall-clock jumps), emitting one structured
        bco_history.jsonl alert per episode and cooldown-gated tray reminders.
        """
        if (
            self.first_heartbeat_received
            or self.system_suspended
            or self.contingency_triggered
            or self.sentry_wait_alert_sec <= 0
        ):
            return None

        current_mono = time.monotonic() if now_mono is None else float(now_mono)
        wait_sec = max(0.0, current_mono - self._waiting_sentry_since_mono)
        if wait_sec < self.sentry_wait_alert_sec:
            return None

        gw_txt = "ONLINE" if self.gateway_online else "OFFLINE"
        post_boot = bool((self.last_auto_scan_summary or {}).get("post_boot_recovery_detected", False))

        if not self._sentry_wait_alert_active:
            self._sentry_wait_alert_active = True
            self._sentry_wait_alert_count = 1
            self._last_sentry_wait_alert_mono = current_mono
            wait_rounded = round(wait_sec, 1)
            logger.warning(
                f"[WATCHDOG] WAITING_FOR_SENTRY exceeded {self.sentry_wait_alert_sec:.0f}s "
                f"(elapsed={wait_rounded}s, gw={self.gateway_ip}:{gw_txt}, post_boot={post_boot}). "
                "Proteksi belum ARMED."
            )
            self._record_history(
                "SENTRY_WAIT_TIMEOUT_ALERT",
                f"ESP32-C3 Sentry belum terhubung setelah {wait_rounded:.1f}s (Proteksi belum ARMED)",
                {
                    "wait_duration_sec": wait_rounded,
                    "alert_threshold_sec": self.sentry_wait_alert_sec,
                    "cooldown_sec": self.sentry_wait_alert_cooldown_sec,
                    "gateway_ip": self.gateway_ip,
                    "gateway_online": self.gateway_online,
                    "post_boot_recovery_detected": post_boot,
                    "alert_count": 1,
                },
            )
            if self._tray:
                self._tray.notify(
                    "BCO: Sensor ESP32 Belum Terhubung",
                    f"Menunggu {wait_rounded:.0f}s (GW {self.gateway_ip}: {gw_txt}). Proteksi belum ARMED.",
                    is_warning=True,
                )
            self._write_live_state()
            return "INITIAL_ALERT"

        if (
            self.sentry_wait_alert_cooldown_sec > 0
            and self._sentry_wait_alert_count < self.sentry_wait_alert_max_repeats
            and (current_mono - self._last_sentry_wait_alert_mono) >= self.sentry_wait_alert_cooldown_sec
        ):
            self._sentry_wait_alert_count += 1
            self._last_sentry_wait_alert_mono = current_mono
            wait_rounded = round(wait_sec, 1)
            logger.warning(
                f"[WATCHDOG] Reminder #{self._sentry_wait_alert_count}/{self.sentry_wait_alert_max_repeats}: "
                f"ESP32-C3 Sentry masih belum terhubung (elapsed={wait_rounded}s, gw={gw_txt})."
            )
            if self._tray:
                self._tray.notify(
                    "BCO: Sensor ESP32 Masih Offline",
                    f"Sudah {wait_rounded:.0f}s tanpa heartbeat (GW: {gw_txt}). Cek daya/Wi-Fi ESP32.",
                    is_warning=True,
                )
            return "COOLDOWN_REMINDER"

        return None

    def should_skip_timeout_evaluation(self, now: float) -> bool:
        """
        Skip Path B/C evaluation while a mitigation modal is active,
        during abort cooldown or verification backoff, before first hardware heartbeat
        when armed-only is enabled, or during initial startup grace period.
        """
        with self.pipeline_lock:
            if self.contingency_triggered:
                return True
        if self.system_suspended or now < self.resume_grace_until:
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
        if self.system_suspended or time.perf_counter() < self.resume_grace_until:
            logger.info("Pre-trigger verification skipped: system is suspended or in post-resume grace window.")
            if not self.system_suspended and not self.contingency_triggered:
                self.contingency_state = "POST_RESUME_GRACE"
            self._write_live_state()
            return False, "SLEEP_OR_RESUME_GRACE_ACTIVE"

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
                if self.system_suspended or time.perf_counter() < self.resume_grace_until:
                    logger.info("Fast-Path verification cancelled: system entered sleep or post-resume grace.")
                    if not self.system_suspended and not self.contingency_triggered:
                        self.contingency_state = "POST_RESUME_GRACE"
                    self._write_live_state()
                    return False, "SLEEP_OR_RESUME_GRACE_ACTIVE"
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
        beacon_scan_done = False
        beacon_ssids: List[str] = []
        beacon_scan_err: Optional[str] = None
        mid_scan_at = min(3.5, max(0.2, self.disconnect_verify_sec) * 0.5)
        deadline = verify_started_at + max(0.2, self.disconnect_verify_sec)
        probes_done = 0

        while True:
            if not self.running or self.is_stop_requested():
                return False, "STOP_REQUESTED_DURING_VERIFY"

            if self.system_suspended or time.perf_counter() < self.resume_grace_until:
                logger.info("Pre-trigger verification cancelled: system entered sleep or post-resume grace.")
                if not self.system_suspended and not self.contingency_triggered:
                    self.contingency_state = "POST_RESUME_GRACE"
                self._write_live_state()
                return False, "SLEEP_OR_RESUME_GRACE_ACTIVE"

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

            # Mid-window (~3.5s) active radio scan when gateway appears offline (Path B candidate)
            if (not beacon_scan_done) and gw_success == 0 and (now - verify_started_at) >= mid_scan_at:
                beacon_ssids, beacon_scan_err = self._scan_wifi_ssids()
                beacon_scan_done = True
                if self.last_heartbeat_time > verify_started_at:
                    self.contingency_state = "IDLE / ARMED"
                    self._write_live_state()
                    return False, "RECOVERED_HEARTBEAT_DURING_VERIFY"
                if SOFTAP_BEACON_SSID in beacon_ssids:
                    break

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

        # Case 2: Path B Candidate (Gateway failed every active probe) -> check SoftAP Alive Beacon first!
        if gw_success == 0 and gw_fail >= 2:
            if not beacon_scan_done:
                beacon_ssids, beacon_scan_err = self._scan_wifi_ssids()
                beacon_scan_done = True

            if SOFTAP_BEACON_SSID in beacon_ssids:
                logger.warning(
                    f"Pre-trigger verification ABORTED Path B: Detected ESP32 SoftAP beacon '{SOFTAP_BEACON_SSID}' "
                    f"while Gateway {self.gateway_ip} is unreachable -> ROUTER_DOWN_MAINS_OK (15s backoff)."
                )
                self.contingency_state = "ROUTER_DOWN (MAINS_OK)"
                self.verify_backoff_until = time.perf_counter() + 15.0
                self.last_verification_summary = {
                    "path": "PATH_B_CANCELLED",
                    "verified": False,
                    "outcome": "ROUTER_DOWN_MAINS_OK",
                    "beacon_ssid": SOFTAP_BEACON_SSID,
                    "gw_success": gw_success,
                    "gw_fail": gw_fail,
                    "sentry_icmp_alive": sentry_icmp_alive,
                    "scan_error": beacon_scan_err,
                    "timestamp": time.time(),
                }
                self._write_live_state()
                if self._tray:
                    self._tray.notify(
                        "BCO: Router Mati (Listrik PLN Aman)",
                        f"Beacon '{SOFTAP_BEACON_SSID}' terdeteksi. Shutdown dibatalkan (backoff 15s).",
                        is_warning=True,
                    )
                return False, "ROUTER_DOWN_MAINS_OK"

            verified_reason = (
                f"VERIFIED_PATH_B_DUAL_LINK_FAILURE: ESP32 silent, beacon '{SOFTAP_BEACON_SSID}' absent, "
                f"& Gateway {self.gateway_ip} failed {gw_fail}/{gw_fail} active verification probes"
            )
            self.last_verification_summary = {
                "path": "PATH_B",
                "verified": True,
                "outcome": "DUAL_LINK_CONFIRMED",
                "gw_success": gw_success,
                "gw_fail": gw_fail,
                "sentry_icmp_alive": sentry_icmp_alive,
                "beacon_checked": beacon_scan_done,
                "scan_error": beacon_scan_err,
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
            self._reset_waiting_sentry_watchdog()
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
            self.auditor = AuditLogger(log_dir=self.log_dir, dry_run=self.dry_run)

        self._write_live_state()
        logger.warning(f"!!! CONTINGENCY ACTIVATED: {trigger_reason} !!!")
        self.auditor.record_event(
            "TRIGGER",
            "BLACKOUT_CONFIRMED",
            {"reason": trigger_reason, "dry_run": self.dry_run}
        )

        # -------------------------------------------------------------
        # PHASE 1: Admin Presence Confirmation Popup (or Proxmox Headless Bypass)
        # -------------------------------------------------------------
        if self.presence_prompt_mode == "headless_auto":
            logger.info("Executing Phase 1: Bypassed GUI popup (presence_prompt_mode='headless_auto').")
            self.auditor.record_event("PHASE_1_GUI", "HEADLESS_AUTO_BYPASS", {"mode": self.presence_prompt_mode})
            countdown_result = "HEADLESS_AUTO"
        else:
            logger.info("Executing Phase 1: Admin Presence Confirmation Popup...")
            self.auditor.record_event(
                "PHASE_1_GUI",
                "COUNTDOWN_STARTED",
                {
                    "seconds": self.countdown_seconds,
                    "position": self.popup_position,
                    "wake_display": self.wake_display_on_countdown,
                },
            )

            countdown_started_at = time.perf_counter()
            self._countdown_recovery_streak = 0
            self._in_countdown = True
            is_sim_trigger = "SIMULATED" in str(trigger_reason).upper()
            recovery_fn = None
            if self.auto_cancel_countdown_on_recovery and not is_sim_trigger:
                def _check_countdown_recovery() -> bool:
                    if self.last_heartbeat_time <= countdown_started_at:
                        return False
                    if self._countdown_recovery_streak >= self.countdown_recovery_heartbeats_required:
                        return True
                    return self.countdown_recovery_heartbeats_required <= 1
                recovery_fn = _check_countdown_recovery
            stop_fn = lambda: self.is_stop_requested()

            try:
                try:
                    countdown_result = run_countdown_modal(
                        countdown_seconds=self.countdown_seconds,
                        vocal_alert=False,
                        trigger_reason=trigger_reason,
                        recovery_check_fn=recovery_fn,
                        stop_check_fn=stop_fn,
                        position=self.popup_position,
                        wake_display=self.wake_display_on_countdown,
                    )
                except TypeError:
                    # Compatibility if a unit test monkeypatches run_countdown_modal with legacy signature
                    countdown_result = run_countdown_modal(
                        countdown_seconds=self.countdown_seconds,
                        vocal_alert=False,
                        trigger_reason=trigger_reason,
                    )
            except Exception as gui_exc:
                logger.warning(
                    f"Phase 1 GUI popup raised {type(gui_exc).__name__}: {gui_exc}. "
                    "Falling back to EXPIRED for fail-safe mitigation."
                )
                countdown_result = "EXPIRED"
            finally:
                self._in_countdown = False

        self.auditor.record_phase_result("PHASE_1_GUI", {"result": countdown_result})

        if countdown_result == "STOP_DAEMON":
            logger.warning("User requested FULL DAEMON STOP from countdown modal.")
            self.auditor.record_event("PHASE_1_GUI", "USER_STOPPED_DAEMON", {"action": "TERMINATE_DAEMON"})
            self.auditor.save_report()
            self._record_history(
                "BCO_PROTOCOL_TRIGGERED",
                f"Trigger '{trigger_reason}' -> STOP_DAEMON",
                {"trigger_reason": trigger_reason, "outcome": "STOP_DAEMON", "dry_run": self.dry_run},
            )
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
            self._record_history(
                "BCO_PROTOCOL_TRIGGERED",
                f"Trigger '{trigger_reason}' -> AUTO_CANCELLED_RECOVERED",
                {
                    "trigger_reason": trigger_reason,
                    "outcome": "AUTO_CANCELLED_RECOVERED",
                    "dry_run": self.dry_run,
                    "required_heartbeats": self.countdown_recovery_heartbeats_required,
                },
            )
            with self.pipeline_lock:
                self.contingency_triggered = False
                self.trigger_reason = ""
                self.contingency_state = "IDLE / ARMED"
                self._pending_fast_path_reason = None
                self._countdown_recovery_streak = 0
                self._healthy_recovery_streak = 0
                self.abort_cooldown_until = 0.0
                self.verify_backoff_until = 0.0
                self.first_heartbeat_received = True
            self._write_live_state()
            if self._tray:
                self._tray.notify(
                    "BCO: Listrik Pulih — Shutdown Dibatalkan",
                    f"Sensor stabil ({self.countdown_recovery_heartbeats_required} paket HEALTHY). Sistem kembali SIAGA.",
                    is_warning=False,
                )
            return False

        if countdown_result == "CANCELLED":
            logger.info("Admin confirmed presence (Manual Override). Skipping Office Save/EndTask/Shutdown and entering cooldown.")
            self.auditor.record_event("PHASE_1_GUI", "ADMIN_PRESENT_MANUAL_OVERRIDE", {"action": "RESUME_MONITORING"})
            self.auditor.save_report()
            self._record_history(
                "BCO_PROTOCOL_TRIGGERED",
                f"Trigger '{trigger_reason}' -> CANCELLED (Admin Manual Override)",
                {"trigger_reason": trigger_reason, "outcome": "CANCELLED", "dry_run": self.dry_run},
            )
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
            self._healthy_recovery_streak = 0
            self._reset_waiting_sentry_watchdog()
            self._write_live_state()
            return False

        if countdown_result == "EXECUTE_NOW":
            logger.warning("Admin confirmed immediate autonomous execution (EXECUTE_NOW).")
            self.auditor.record_event("PHASE_1_GUI", "USER_CONFIRMED_AUTO_RUN", {"action": "EXECUTE_MITIGATION"})

        self.contingency_state = "EXECUTING_MITIGATION"
        self._write_live_state()

        # Pre-Mitigation forensic snapshot of important & render workloads
        pre_snap = capture_important_apps_snapshot(redact_browser_titles=self.redact_browser_window_titles)
        self.auditor.record_event("PRE_MITIGATION_SNAPSHOT", "IMPORTANT_APPS", pre_snap)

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
        self.auditor.record_event(
            "PHASE_3_PROCESS",
            "SCAN_AND_NOTIFY",
            {"dry_run": self.dry_run, "browser_close_mode": self.browser_close_mode},
        )

        process_summary = mitigate_processes(
            dry_run=self.dry_run,
            browser_grace_sec=self.browser_grace_sec,
            render_grace_sec=self.render_grace_sec,
            browser_close_mode=self.browser_close_mode,
        )
        self.auditor.record_phase_result("PHASE_3_PROCESS", process_summary)

        # Post-Mitigation forensic snapshot (before Phase 4 shutdown / flush)
        post_snap = capture_important_apps_snapshot(redact_browser_titles=self.redact_browser_window_titles)
        self.auditor.record_event("POST_MITIGATION_SNAPSHOT", "IMPORTANT_APPS", post_snap)

        # -------------------------------------------------------------
        # PHASE 4: Pre-Shutdown Verification Gate, Flush & OS Shutdown
        # -------------------------------------------------------------
        logger.info("Executing Phase 4: Pre-Shutdown Verification & Audit Finalization...")
        office_saved = int((office_summary or {}).get("total_documents_saved", 0)) if isinstance(office_summary, dict) else 0
        office_errors = int((office_summary or {}).get("total_errors", 0)) if isinstance(office_summary, dict) else 0
        apps_mitigated = int((process_summary or {}).get("mitigated_count", 0)) if isinstance(process_summary, dict) else 0
        mandatory_endtask = int((process_summary or {}).get("mandatory_endtask_count", 0)) if isinstance(process_summary, dict) else 0
        escalated_cnt = int((process_summary or {}).get("escalated_terminated_count", 0)) if isinstance(process_summary, dict) else 0
        remaining_endtask = int((process_summary or {}).get("remaining_endtask_count", 0)) if isinstance(process_summary, dict) else 0
        pre_shutdown_verify = {
            "office_saved": office_saved,
            "office_errors": office_errors,
            "apps_mitigated": apps_mitigated,
            "mandatory_endtask_count": mandatory_endtask,
            "escalated_terminated_count": escalated_cnt,
            "remaining_endtask_count": remaining_endtask,
            "flush_seconds": self.post_mitigation_flush_sec if not self.dry_run else 0.0,
        }
        logger.info(
            f"[PRE-SHUTDOWN VERIFY] OfficeSaved={office_saved}, OfficeErrors={office_errors}, "
            f"AppsMitigated={apps_mitigated}, MandatoryEndTask={mandatory_endtask}, "
            f"Escalated={escalated_cnt}, RemainingEndTask={remaining_endtask}"
        )
        if not self.dry_run and self.post_mitigation_flush_sec > 0:
            logger.info(f"Waiting {self.post_mitigation_flush_sec:.1f}s for disk/NTFS write flush before Phase 4 finalization...")
            time.sleep(self.post_mitigation_flush_sec)

        shutdown_allowed = (not self.dry_run) and self.enable_os_shutdown
        phase4_status = (
            "EXECUTING_SHUTDOWN"
            if shutdown_allowed
            else ("SIMULATED_SUCCESS" if self.dry_run else "SHUTDOWN_DISABLED")
        )
        self.auditor.record_phase_result(
            "PHASE_4_SHUTDOWN",
            {
                "dry_run": self.dry_run,
                "enable_os_shutdown": self.enable_os_shutdown,
                "pre_shutdown_verify": pre_shutdown_verify,
                "status": phase4_status,
            },
        )
        report_file = self.auditor.save_report()
        logger.info(f"Final forensic audit report saved to: {report_file}")

        saved_docs: List[str] = []
        if isinstance(office_summary, dict):
            details = office_summary.get("details") or {}
            for app_res in details.values():
                if isinstance(app_res, dict):
                    saved_docs.extend(app_res.get("saved_documents") or [])

        recovery_payload = {
            "session_id": self.auditor.session_id,
            "timestamp_wib": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S WIB"),
            "host_name": socket.gethostname().strip().upper(),
            "trigger_reason": trigger_reason,
            "dry_run": self.dry_run,
            "enable_os_shutdown": self.enable_os_shutdown,
            "saved_documents": saved_docs,
            "pre_mitigation_snapshot": pre_snap,
            "post_mitigation_snapshot": post_snap,
            "pre_shutdown_verify": pre_shutdown_verify,
            "audit_report_path": report_file,
            "acknowledged": bool(self.dry_run),
        }
        try:
            os.makedirs(self.log_dir, exist_ok=True)
            tmp_rec = self.recovery_state_path + ".tmp"
            with open(tmp_rec, "w", encoding="utf-8") as rf:
                json.dump(recovery_payload, rf, indent=2, ensure_ascii=False)
            os.replace(tmp_rec, self.recovery_state_path)
        except Exception as rec_err:
            logger.debug(f"Could not write recovery state file: {rec_err}")

        self._record_history(
            "BCO_PROTOCOL_TRIGGERED",
            f"Trigger '{trigger_reason}' -> {countdown_result} ({phase4_status})",
            {
                "trigger_reason": trigger_reason,
                "outcome": countdown_result,
                "phase4_status": phase4_status,
                "dry_run": self.dry_run,
                "enable_os_shutdown": self.enable_os_shutdown,
                "office_saved": office_saved,
                "apps_mitigated": apps_mitigated,
                "mandatory_endtask_count": mandatory_endtask,
                "audit_report_path": report_file,
            },
        )

        if self.dry_run:
            self.contingency_state = "DRY_RUN_COMPLETED"
            self._write_live_state()
            logger.info("==========================================================================")
            logger.info("[DRY_RUN PROTECTED] Simulasi pemadaman OS berhasil tanpa shutdown nyata.")
            logger.info("Command: shutdown /s /f /t 3 (DILEWATI KARENA DRY_RUN = TRUE)")
            logger.info("==========================================================================")
            if self.auto_rearm_on_non_shutdown:
                self._enter_auto_rearm_wait()
                return False
        elif not self.enable_os_shutdown:
            self.contingency_state = "MITIGATION_COMPLETED (SHUTDOWN_DISABLED)"
            self._write_live_state()
            logger.warning("==========================================================================")
            logger.warning("[SHUTDOWN DISABLED] Penyelamatan Office & mitigasi proses selesai.")
            logger.warning("Command: shutdown /s /f /t 3 (DILEWATI KARENA enable_os_shutdown = FALSE)")
            logger.warning("==========================================================================")
            if self.auto_rearm_on_non_shutdown:
                self._enter_auto_rearm_wait()
                return False
        else:
            self.contingency_state = "SHUTDOWN_EXECUTING"
            self._write_live_state()
            logger.critical("PERINGATAN: Mengeksekusi penutupan sistem operasi nyata...")
            self._flush_log_handlers()
            subprocess.run(
                [
                    "shutdown",
                    "/s",
                    "/f",
                    "/t",
                    "3",
                    "/c",
                    "BCO: Blackout Contingency Shutdown (Save & End-Task Complete)",
                ],
                creationflags=CREATE_NO_WINDOW,
            )
        return True

    def _enter_auto_rearm_wait(self) -> None:
        """Reset pipeline state after non-shutdown completion and await stable ESP32 re-arm."""
        logger.info(
            "[AUTO-REARM] Mode non-shutdown aktif: daemon tetap hidup dalam status "
            "WAITING_FOR_SENTRY (AUTO_REARM) menunggu ESP32 menyala kembali."
        )
        now_rearm = time.perf_counter()
        with self.pipeline_lock:
            self.contingency_triggered = False
            self.trigger_reason = ""
            self._pending_fast_path_reason = None
            self._awaiting_rearm = True
            self._healthy_recovery_streak = 0
            self.first_heartbeat_received = False
            self.abort_cooldown_until = 0.0
            self.verify_backoff_until = 0.0
            self.contingency_state = "WAITING_FOR_SENTRY (AUTO_REARM)"
            self.last_heartbeat_time = now_rearm
            self.start_time = now_rearm
            self._reset_waiting_sentry_watchdog()
        self._write_live_state()

    def _should_start_tray(self) -> bool:
        if not self.enable_tray_icon:
            return False
        if os.environ.get("BCO_DISABLE_TRAY", "").strip() == "1":
            return False
        if "PYTEST_CURRENT_TEST" in os.environ:
            return False
        return os.name == "nt"

    def run_daemon(self):
        """Main supervision loop implementing host lock, startup auto-scan, active verify & 3-path decision tree."""
        auth_ok, auth_msg = verify_host_authorization(
            allowed_hostnames=self.allowed_hostnames,
            require_install_marker=self.require_install_marker,
            marker_path=self.install_marker_path,
        )
        if not auth_ok:
            logger.critical(f"UNAUTHORIZED_HOST_BLOCKED: {auth_msg}")
            self._record_history(
                "UNAUTHORIZED_HOST_BLOCKED",
                auth_msg,
                {"host_name": socket.gethostname().strip().upper()},
            )
            self.contingency_state = "UNAUTHORIZED_HOST"
            self.running = False
            self._write_live_state()
            self._remove_pid_file()
            return

        self.running = True
        self.start_time = time.perf_counter()
        self.last_heartbeat_time = self.start_time
        self.first_heartbeat_received = False
        self._reset_waiting_sentry_watchdog()
        self.system_monitor.reset_start_time()
        with self.pipeline_lock:
            self._pending_fast_path_reason = None
        self._wakeup_event.clear()
        self._write_pid_file()
        self._write_live_state()

        start_event_type = "SYSTEM_BOOT_AUTORUN" if self.launch_mode == "AUTO_RUN_STARTUP" else "DAEMON_STARTED_MANUAL"
        self._record_history(
            start_event_type,
            f"BCO Daemon started ({self.launch_mode})",
            {
                "launch_mode": self.launch_mode,
                "dry_run": self.dry_run,
                "enable_os_shutdown": self.enable_os_shutdown,
                "udp_port": self.udp_port,
                "gateway_ip": self.gateway_ip,
                "host_auth": auth_msg,
            },
        )

        logger.info(f"=== Blackout Contingency Orchestrator {BCO_DISPLAY_NAME} Started ===")
        logger.info(
            f"Config: HostAuth={auth_msg}, HeartbeatTimeout={self.heartbeat_timeout_sec}s, "
            f"DisconnectVerify={self.disconnect_verify_sec}s, FastPathVerify={self.fast_path_verify_sec}s, "
            f"RequireHeartbeatToArm={self.require_heartbeat_to_arm}, AllowPathC={self.allow_path_c_trigger}, "
            f"Gateway={self.gateway_ip}, UDP={self.udp_port}, Countdown={self.countdown_seconds}s, "
            f"PresenceMode={self.presence_prompt_mode}, PopupPos={self.popup_position}, "
            f"WakeDisplay={self.wake_display_on_countdown}, "
            f"DryRun={self.dry_run}, EnableShutdown={self.enable_os_shutdown}"
        )
        if self.presence_prompt_mode == "interactive_corner_prompt" and sys.platform == "win32":
            desk = get_current_desktop_name()
            if desk and desk.lower() != "default":
                logger.warning(
                    f"NON_INTERACTIVE_DESKTOP_DETECTED: Daemon running on desktop '{desk}' (not 'Default'). "
                    "Interactive popup and user windows will NOT be visible on the main screen; "
                    "launch via RUN_BCO.bat from Windows Explorer instead."
                )

        if self._should_start_tray():
            self._tray = SystemTrayIndicator(
                get_snapshot_fn=lambda: self.build_live_snapshot(),
                on_stop_request=lambda: self.request_clean_stop("TRAY_MENU"),
                log_file_path=self.log_file_path,
                icon_dir=os.path.join(self.log_dir, "icons"),
                history_file_path=self.history_log_path,
                on_os_shutdown=self._handle_manual_os_shutdown,
                on_power_suspend=self._handle_system_suspend,
                on_power_resume=self._handle_system_resume,
            )
            self._tray.start()

        t_udp = threading.Thread(target=self._udp_listener_worker, daemon=True)
        t_gw = threading.Thread(target=self._gateway_watcher_worker, daemon=True)

        t_udp.start()
        t_gw.start()

        if self.auto_scan_on_startup:
            def _auto_scan_bg():
                try:
                    self.run_startup_auto_scan()
                    self._write_live_state()
                except Exception as exc:
                    logger.debug(f"Startup auto-scan error: {exc}")
            threading.Thread(target=_auto_scan_bg, daemon=True).start()

        try:
            last_state_write = 0.0
            last_health_log = self.start_time
            prev_loop_perf = self.start_time
            prev_loop_epoch = time.time()
            while self.running:
                if self.is_stop_requested():
                    logger.warning("Stop flag detected (bco_stop.flag). Shutting down daemon cleanly.")
                    self._record_history(
                        "MANUAL_DAEMON_STOP",
                        "Daemon stopped by external stop flag (bco_stop.flag)",
                        {"reason": "STOP_FLAG", "contingency_state": self.contingency_state},
                    )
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
                now_epoch = time.time()
                clock_jump = self.detect_sleep_clock_jump(prev_loop_perf, now, prev_loop_epoch, now_epoch)
                prev_loop_perf = now
                prev_loop_epoch = now_epoch
                if clock_jump is not None and not self.contingency_triggered:
                    self._handle_system_resume(source="CLOCK_JUMP_DETECTED", jump_sec=clock_jump)
                    now = time.perf_counter()
                    prev_loop_perf = now
                    prev_loop_epoch = time.time()

                if (
                    not self.system_suspended
                    and not self.contingency_triggered
                    and self.contingency_state.startswith("POST_RESUME_GRACE")
                    and now >= self.resume_grace_until
                ):
                    self.contingency_state = "IDLE / ARMED"

                if now - last_state_write >= 0.5:
                    self._write_live_state()
                    last_state_write = now

                if self.running:
                    self.evaluate_waiting_sentry_watchdog()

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
                    prev_loop_perf = time.perf_counter()
                    prev_loop_epoch = time.time()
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
                        prev_loop_perf = time.perf_counter()
                        prev_loop_epoch = time.time()

                self._wakeup_event.wait(timeout=0.05)
        except KeyboardInterrupt:
            logger.info("Daemon interrupted by user (Ctrl+C). Exiting cleanly.")
            self._record_history(
                "MANUAL_DAEMON_STOP",
                "Daemon interrupted by user (Ctrl+C)",
                {"reason": "KEYBOARD_INTERRUPT", "contingency_state": self.contingency_state},
            )
        finally:
            self.running = False
            if self._tray:
                self._tray.stop()
                self._tray = None
            self._remove_pid_file()


def _install_signal_handlers(daemon: MasterDaemon) -> None:
    def _handle_stop(signum, frame):
        logger.info(f"Received stop signal ({signum}). Exiting daemon cleanly.")
        daemon._record_history(
            "MANUAL_DAEMON_STOP",
            f"Daemon stopped by signal ({signum})",
            {"reason": f"SIGNAL_{signum}", "contingency_state": daemon.contingency_state},
        )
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
