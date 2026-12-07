"""
BCO Subsystem: Native Windows System Tray Indicator (tray_indicator.py)
Provides a lightweight, zero-GUI background icon in the Windows System Tray
(Notification Area / Hidden Icons overflow) showing live BCO status, Active Time,
Desktop/System health, ESP32 sensor state, and an instant right-click Stop kill-switch.
Uses native Win32 Shell_NotifyIcon via pywin32 + Pillow (no external tray packages required).
"""

import os
import sys
import time
import ctypes
import logging
import threading
from typing import Callable, Dict, Any, Optional

try:
    from version import BCO_VERSION
except ImportError:
    BCO_VERSION = "1.1.1"

logger = logging.getLogger("BCO.Tray")

try:
    import win32api
    import win32con
    import win32gui
    WIN32_AVAILABLE = (os.name == "nt")
except ImportError:
    WIN32_AVAILABLE = False

try:
    from PIL import Image, ImageDraw
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False

WM_TRAY_ICON = 0x8000 + 20  # WM_APP + 20
TIMER_REFRESH_ID = 1001
TIMER_REFRESH_MS = 2000

CMD_SHOW_BALLOON = 2001
CMD_OPEN_LOG = 2002
CMD_STOP_DAEMON = 2003
CMD_OPEN_HISTORY = 2004
CMD_OPEN_LOG_FOLDER = 2005
WM_QUERYENDSESSION = getattr(win32con, "WM_QUERYENDSESSION", 0x0011) if win32con else 0x0011
WM_ENDSESSION = getattr(win32con, "WM_ENDSESSION", 0x0016) if win32con else 0x0016
WM_POWERBROADCAST = getattr(win32con, "WM_POWERBROADCAST", 0x0218) if win32con else 0x0218
PBT_APMSUSPEND = getattr(win32con, "PBT_APMSUSPEND", 0x0004) if win32con else 0x0004
PBT_APMRESUMESUSPEND = getattr(win32con, "PBT_APMRESUMESUSPEND", 0x0007) if win32con else 0x0007
PBT_APMRESUMEAUTOMATIC = getattr(win32con, "PBT_APMRESUMEAUTOMATIC", 0x0012) if win32con else 0x0012

STATE_COLORS = {
    "STANDBY": ("#2980b9", "#ecf0f1"),    # Blue: Waiting for ESP32
    "ARMED": ("#27ae60", "#ffffff"),      # Green: Sentry Connected & Healthy
    "VERIFYING": ("#f39c12", "#1a1a1a"),  # Amber: Verifying disconnect / Cooldown
    "ALERT": ("#e74c3c", "#ffffff"),      # Red: Blackout / Countdown Active
}


def format_mode_label(snapshot: Dict[str, Any]) -> str:
    """Formats a clear 3-tier execution mode string from live daemon snapshot."""
    if bool(snapshot.get("dry_run", True)):
        return "DRY-RUN (Simulasi Aman)"
    if bool(snapshot.get("enable_os_shutdown", False)):
        return "LIVE (Full Shutdown Aktif)"
    return "LIVE (Save & End-Task | Shutdown OFF)"


def resolve_tray_state_key(snapshot: Dict[str, Any]) -> str:
    """Maps daemon live snapshot to one of the 4 tray icon visual states."""
    cstate = str(snapshot.get("contingency_state", "")).upper()
    if any(k in cstate for k in ("PRE_ALERT", "EXECUTING", "SHUTDOWN", "COUNTDOWN")):
        return "ALERT"
    if "SLEEP" in cstate:
        return "STANDBY"
    if any(k in cstate for k in ("VERIFY", "COOLDOWN", "DISCONNECTED", "DEGRADED", "RESUME")):
        return "VERIFYING"
    if snapshot.get("sentry_connected"):
        return "ARMED"
    if snapshot.get("sentry_wait_alert_active"):
        return "VERIFYING"
    return "STANDBY"


def build_tray_tooltip(snapshot: Dict[str, Any]) -> str:
    """
    Builds a concise <= 127-char Windows NOTIFYICONDATA tooltip containing
    BCO state, Active Time, Desktop condition, and Sentry/Gateway state.
    """
    state_key = resolve_tray_state_key(snapshot)
    health = snapshot.get("system_health") or {}
    active_hms = health.get("active_time_hms", "00:00:00")
    desk = health.get("desktop_condition", "NORMAL")
    cpu = health.get("cpu_percent", 0.0)
    ram = health.get("ram_percent", 0.0)
    gw_str = "OK" if snapshot.get("gateway_online", True) else "DOWN"
    mode_str = "DRY" if snapshot.get("dry_run", True) else "LIVE"
    cstate = str(snapshot.get("contingency_state", "WAITING")).upper()

    if "SLEEP" in cstate:
        sentry_line = "Mode Sleep (S3)"
    elif "RESUME" in cstate:
        sentry_line = "Bangun Sleep..."
    elif snapshot.get("sentry_connected"):
        v_sense = float(snapshot.get("v_sense", 0.0))
        rssi = int(snapshot.get("rssi", -99))
        sentry_line = f"ESP32 {v_sense:.2f}V {rssi}dBm"
    else:
        if "VERIFY" in cstate:
            sentry_line = "Cek Diskonek..."
        elif "COOLDOWN" in cstate:
            sentry_line = "Cooldown"
        elif snapshot.get("sentry_wait_alert_active"):
            sentry_line = "ESP32 Timeout >60s"
        else:
            sentry_line = "ESP32 Belum Konek"

    tip = (
        f"BCO [{state_key}] Aktif {active_hms}\n"
        f"PC:{desk} CPU:{cpu:.0f}% RAM:{ram:.0f}%\n"
        f"{sentry_line} | GW:{gw_str} | {mode_str}"
    )
    if len(tip) > 127:
        tip = tip[:124] + "..."
    return tip


def generate_state_icon_file(icon_dir: str, state_key: str) -> Optional[str]:
    """Generates a crisp multi-size .ico shield+bolt badge for the given state."""
    if not PIL_AVAILABLE:
        return None
    os.makedirs(icon_dir, exist_ok=True)
    ico_path = os.path.join(icon_dir, f"bco_tray_{state_key.lower()}.ico")
    bg_hex, fg_hex = STATE_COLORS.get(state_key, STATE_COLORS["STANDBY"])

    try:
        size = 64
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        # Rounded shield-like badge background
        draw.rounded_rectangle(
            [4, 4, size - 5, size - 5],
            radius=14,
            fill=bg_hex,
            outline="#ffffff",
            width=3,
        )

        # Crisp lightning bolt symbol in center
        bolt = [
            (36, 12),
            (19, 34),
            (31, 34),
            (26, 52),
            (45, 29),
            (33, 29),
        ]
        draw.polygon(bolt, fill=fg_hex)

        img.save(ico_path, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48)])
        return ico_path
    except Exception as e:
        logger.debug(f"Could not generate tray icon '{state_key}': {e}")
        return None


class SystemTrayIndicator:
    """
    Runs a dedicated background Win32 message loop hosting the BCO System Tray icon.
    Completely non-blocking to MasterDaemon and cleans up cleanly on stop().
    """

    def __init__(
        self,
        get_snapshot_fn: Callable[[], Dict[str, Any]],
        on_stop_request: Callable[[], None],
        log_file_path: str,
        icon_dir: str,
        history_file_path: Optional[str] = None,
        on_os_shutdown: Optional[Callable[[str], None]] = None,
        on_power_suspend: Optional[Callable[[str], None]] = None,
        on_power_resume: Optional[Callable[[str], None]] = None,
    ):
        self.get_snapshot_fn = get_snapshot_fn
        self.on_stop_request = on_stop_request
        self.log_file_path = log_file_path
        self.icon_dir = icon_dir
        self.history_file_path = history_file_path or os.path.join(os.path.dirname(log_file_path), "bco_history.log")
        self.on_os_shutdown = on_os_shutdown
        self.on_power_suspend = on_power_suspend
        self.on_power_resume = on_power_resume
        self._os_shutdown_notified = False

        self._thread: Optional[threading.Thread] = None
        self._hwnd: Optional[int] = None
        self._class_atom = None
        self._class_name = f"BCO_TrayWindow_{os.getpid()}_{int(time.time() * 1000)}"
        self._running = False
        self._ready_event = threading.Event()
        self._icon_handles: Dict[str, int] = {}
        self._current_state_key = "STANDBY"
        self._last_tooltip = ""
        self._taskbar_created_msg = 0

    def start(self) -> bool:
        """Starts the tray icon background thread. Returns False if unavailable."""
        if not WIN32_AVAILABLE:
            logger.info("System tray skipped (non-Windows or pywin32 unavailable).")
            return False
        if self._running:
            return True

        self._running = True
        self._ready_event.clear()
        self._thread = threading.Thread(
            target=self._run_message_loop,
            name="BCO-SystemTray",
            daemon=True,
        )
        self._thread.start()
        self._ready_event.wait(timeout=3.0)
        return self._hwnd is not None

    def stop(self) -> None:
        """Cleanly removes the tray icon and terminates the Win32 message loop."""
        self._running = False
        hwnd = self._hwnd
        if hwnd and WIN32_AVAILABLE:
            try:
                win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
            except Exception:
                pass
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.5)
        self._hwnd = None

    def notify(self, title: str, message: str, is_warning: bool = False) -> None:
        """Shows a native Windows System Tray balloon notification."""
        if not WIN32_AVAILABLE or not self._hwnd:
            return
        try:
            hicon = self._get_hicon(self._current_state_key)
            flags = win32gui.NIF_INFO | win32gui.NIF_TIP | win32gui.NIF_ICON
            info_flags = win32gui.NIIF_WARNING if is_warning else win32gui.NIIF_INFO
            nid = (
                self._hwnd,
                0,
                flags,
                WM_TRAY_ICON,
                hicon,
                self._last_tooltip or "BCO Contingency Daemon",
                message[:255],
                5000,
                title[:63],
                info_flags,
            )
            win32gui.Shell_NotifyIcon(win32gui.NIM_MODIFY, nid)
        except Exception as e:
            logger.debug(f"Tray balloon notification failed: {e}")

    def _load_icons(self) -> None:
        for state_key in STATE_COLORS:
            ico_path = generate_state_icon_file(self.icon_dir, state_key)
            hicon = None
            if ico_path and os.path.exists(ico_path):
                try:
                    hicon = win32gui.LoadImage(
                        0,
                        ico_path,
                        win32con.IMAGE_ICON,
                        0,
                        0,
                        win32con.LR_LOADFROMFILE | win32con.LR_DEFAULTSIZE,
                    )
                except Exception:
                    hicon = None
            if not hicon:
                hicon = win32gui.LoadIcon(0, win32con.IDI_SHIELD if hasattr(win32con, "IDI_SHIELD") else win32con.IDI_APPLICATION)
            self._icon_handles[state_key] = hicon

    def _destroy_icons(self) -> None:
        for hicon in self._icon_handles.values():
            try:
                win32gui.DestroyIcon(hicon)
            except Exception:
                pass
        self._icon_handles.clear()

    def _get_hicon(self, state_key: str) -> int:
        return self._icon_handles.get(
            state_key,
            self._icon_handles.get("STANDBY", win32gui.LoadIcon(0, win32con.IDI_APPLICATION)),
        )

    def _add_or_update_icon(self, add: bool = False) -> None:
        if not self._hwnd:
            return
        try:
            snap = self.get_snapshot_fn()
            state_key = resolve_tray_state_key(snap)
            tooltip = build_tray_tooltip(snap)
            if not add and state_key == self._current_state_key and tooltip == self._last_tooltip:
                return
            self._current_state_key = state_key
            self._last_tooltip = tooltip
            hicon = self._get_hicon(state_key)
            flags = win32gui.NIF_ICON | win32gui.NIF_MESSAGE | win32gui.NIF_TIP
            nid = (self._hwnd, 0, flags, WM_TRAY_ICON, hicon, tooltip)
            action = win32gui.NIM_ADD if add else win32gui.NIM_MODIFY
            win32gui.Shell_NotifyIcon(action, nid)
        except Exception as e:
            logger.debug(f"Tray icon update failed (add={add}): {e}")

    def _remove_icon(self) -> None:
        if not self._hwnd:
            return
        try:
            win32gui.Shell_NotifyIcon(win32gui.NIM_DELETE, (self._hwnd, 0))
        except Exception:
            pass

    def _show_status_balloon(self) -> None:
        snap = self.get_snapshot_fn()
        health = snap.get("system_health") or {}
        state_key = resolve_tray_state_key(snap)
        active_id = health.get("active_time_id", "00j 00m 00d")
        desk_line = health.get("summary_line", "NORMAL")
        gw_ip = snap.get("gateway_ip", "192.168.1.1")
        gw_status = "ONLINE" if snap.get("gateway_online", True) else "OFFLINE"
        if snap.get("sentry_connected"):
            sensor_txt = f"ESP32 OK ({snap.get('sentry_ip', '-')}, {float(snap.get('v_sense', 0.0)):.2f}V)"
        else:
            sensor_txt = f"ESP32 Belum Terkoneksi ({snap.get('contingency_state', 'STANDBY')})"
        mode_txt = format_mode_label(snap)
        msg = (
            f"Aktif: {active_id} | Mode: {mode_txt}\n"
            f"Sensor: {sensor_txt}\n"
            f"GW {gw_ip}: {gw_status}\n"
            f"Desktop: {desk_line}"
        )
        self.notify(f"BCO v{BCO_VERSION} [{state_key}]", msg, is_warning=(state_key in ("VERIFYING", "ALERT")))

    def _show_context_menu(self) -> None:
        if not self._hwnd:
            return
        snap = self.get_snapshot_fn()
        health = snap.get("system_health") or {}
        state_key = resolve_tray_state_key(snap)
        cstate = str(snap.get("contingency_state", "WAITING_FOR_SENTRY"))
        active_id = health.get("active_time_id", "00j 00m 00d")
        started_at = health.get("started_at_wib", "-")
        desk_cond = health.get("desktop_condition", "NORMAL")
        cpu = health.get("cpu_percent", 0.0)
        ram_u = health.get("ram_used_gb", 0.0)
        ram_t = health.get("ram_total_gb", 0.0)
        commit_u = health.get("commit_used_gb", 0.0)
        disk_c = health.get("disk_c_free_gb", 0.0)
        uptime = health.get("os_uptime_str", "-")
        office_list = health.get("office_apps_running") or []
        office_txt = ", ".join(office_list) if office_list else "Tidak ada"
        gw_ip = snap.get("gateway_ip", "192.168.1.1")
        gw_txt = "ONLINE" if snap.get("gateway_online", True) else "OFFLINE"
        mode_txt = format_mode_label(snap)

        if snap.get("sentry_connected"):
            sensor_txt = (
                f"ESP32: TERKONEKSI ({snap.get('sentry_ip', '-')}) | "
                f"{float(snap.get('v_sense', 0.0)):.2f}V | {int(snap.get('rssi', -99))} dBm"
            )
        else:
            sensor_txt = f"ESP32: BELUM TERKONEKSI (UDP :{snap.get('udp_port', 50505)})"

        menu = win32gui.CreatePopupMenu()
        disabled = win32con.MF_STRING | win32con.MF_GRAYED

        win32gui.AppendMenu(menu, disabled, 0, f"BCO Contingency v{BCO_VERSION}  [{state_key} — {cstate}]")
        win32gui.AppendMenu(menu, win32con.MF_SEPARATOR, 0, "")
        win32gui.AppendMenu(menu, disabled, 0, f"Active Time : {active_id} (Sejak {started_at})")
        win32gui.AppendMenu(menu, disabled, 0, f"Desktop     : {desk_cond} | CPU {cpu:.0f}% | RAM {ram_u:.1f}/{ram_t:.0f} GB")
        win32gui.AppendMenu(menu, disabled, 0, f"Mem/Disk    : Commit {commit_u:.1f} GB (<80 GB) | C: {disk_c:.0f} GB free")
        win32gui.AppendMenu(menu, disabled, 0, f"Uptime PC   : {uptime} | Office Aktif: {office_txt}")
        win32gui.AppendMenu(menu, disabled, 0, sensor_txt)
        win32gui.AppendMenu(menu, disabled, 0, f"Gateway     : {gw_ip} ({gw_txt}) | Mode: {mode_txt}")
        win32gui.AppendMenu(menu, win32con.MF_SEPARATOR, 0, "")
        win32gui.AppendMenu(menu, win32con.MF_STRING, CMD_SHOW_BALLOON, "Tampilkan Ringkasan Status (Notifikasi)")
        win32gui.AppendMenu(menu, win32con.MF_STRING, CMD_OPEN_LOG, "Buka Log Daemon (bco_daemon.log)")
        win32gui.AppendMenu(menu, win32con.MF_STRING, CMD_OPEN_HISTORY, "Buka Riwayat BCO (bco_history.log)")
        win32gui.AppendMenu(menu, win32con.MF_STRING, CMD_OPEN_LOG_FOLDER, r"Buka Folder Log (C:\Contingency_Backup\Logs)")
        win32gui.AppendMenu(menu, win32con.MF_SEPARATOR, 0, "")
        win32gui.AppendMenu(menu, win32con.MF_STRING, CMD_STOP_DAEMON, "Matikan BCO (STOP Daemon)")

        pos = win32gui.GetCursorPos()
        try:
            win32gui.SetForegroundWindow(self._hwnd)
        except Exception:
            pass
        win32gui.TrackPopupMenu(
            menu,
            win32con.TPM_LEFTALIGN | win32con.TPM_BOTTOMALIGN | win32con.TPM_RIGHTBUTTON,
            pos[0],
            pos[1],
            0,
            self._hwnd,
            None,
        )
        win32gui.PostMessage(self._hwnd, win32con.WM_NULL, 0, 0)
        win32gui.DestroyMenu(menu)

    def _handle_os_shutdown_event(self, source: str) -> None:
        """Invoke OS shutdown callback once without blocking Windows shutdown."""
        if self._os_shutdown_notified:
            return
        self._os_shutdown_notified = True
        if self.on_os_shutdown is not None:
            try:
                self.on_os_shutdown(source)
            except Exception as e:
                logger.error(f"OS shutdown callback failed ({source}): {e}")

    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        if msg == self._taskbar_created_msg and self._taskbar_created_msg != 0:
            self._add_or_update_icon(add=True)
            return 0

        if msg == win32con.WM_TIMER and wparam == TIMER_REFRESH_ID:
            if self._running:
                self._add_or_update_icon(add=False)
            return 0

        if msg == WM_TRAY_ICON:
            if lparam in (win32con.WM_RBUTTONUP, win32con.WM_CONTEXTMENU):
                self._show_context_menu()
            elif lparam in (win32con.WM_LBUTTONUP, win32con.WM_LBUTTONDBLCLK):
                self._show_status_balloon()
            return 0

        if msg == win32con.WM_COMMAND:
            cmd_id = win32api.LOWORD(wparam)
            if cmd_id == CMD_SHOW_BALLOON:
                self._show_status_balloon()
            elif cmd_id == CMD_OPEN_LOG:
                try:
                    if os.path.exists(self.log_file_path):
                        os.startfile(self.log_file_path)  # type: ignore[attr-defined]
                except Exception as e:
                    logger.debug(f"Could not open log file: {e}")
            elif cmd_id == CMD_OPEN_HISTORY:
                try:
                    if self.history_file_path and os.path.exists(self.history_file_path):
                        os.startfile(self.history_file_path)  # type: ignore[attr-defined]
                except Exception as e:
                    logger.debug(f"Could not open history file: {e}")
            elif cmd_id == CMD_OPEN_LOG_FOLDER:
                try:
                    log_dir = os.path.dirname(self.log_file_path)
                    if log_dir and os.path.isdir(log_dir):
                        os.startfile(log_dir)  # type: ignore[attr-defined]
                except Exception as e:
                    logger.debug(f"Could not open log folder: {e}")
            elif cmd_id == CMD_STOP_DAEMON:
                logger.warning("User clicked 'Matikan BCO (STOP Daemon)' from System Tray menu.")
                threading.Thread(target=self.on_stop_request, daemon=True).start()
            return 0

        if msg == WM_QUERYENDSESSION:
            self._handle_os_shutdown_event("WM_QUERYENDSESSION")
            return 1

        if msg == WM_POWERBROADCAST:
            if wparam == PBT_APMSUSPEND:
                if self.on_power_suspend:
                    try:
                        self.on_power_suspend("WM_POWERBROADCAST:PBT_APMSUSPEND")
                    except Exception as exc:
                        logger.debug(f"Power suspend callback failed: {exc}")
                return 1
            if wparam in (PBT_APMRESUMEAUTOMATIC, PBT_APMRESUMESUSPEND):
                src = (
                    "WM_POWERBROADCAST:PBT_APMRESUMEAUTOMATIC"
                    if wparam == PBT_APMRESUMEAUTOMATIC
                    else "WM_POWERBROADCAST:PBT_APMRESUMESUSPEND"
                )
                if self.on_power_resume:
                    try:
                        self.on_power_resume(src)
                    except Exception as exc:
                        logger.debug(f"Power resume callback failed: {exc}")
                return 1
            return 1

        if msg == WM_ENDSESSION:
            if wparam:
                self._handle_os_shutdown_event("WM_ENDSESSION")
                try:
                    ctypes.windll.user32.KillTimer(hwnd, TIMER_REFRESH_ID)
                except Exception:
                    pass
                self._remove_icon()
            return 0

        if msg == win32con.WM_CLOSE:
            try:
                ctypes.windll.user32.KillTimer(hwnd, TIMER_REFRESH_ID)
            except Exception:
                pass
            self._remove_icon()
            win32gui.DestroyWindow(hwnd)
            return 0

        if msg == win32con.WM_DESTROY:
            win32gui.PostQuitMessage(0)
            return 0

        return win32gui.DefWindowProc(hwnd, msg, wparam, lparam)

    def _run_message_loop(self) -> None:
        hinst = win32api.GetModuleHandle(None)
        wc = win32gui.WNDCLASS()
        wc.hInstance = hinst
        wc.lpszClassName = self._class_name
        wc.lpfnWndProc = self._wnd_proc

        try:
            self._class_atom = win32gui.RegisterClass(wc)
            self._taskbar_created_msg = win32gui.RegisterWindowMessage("TaskbarCreated")
            self._hwnd = win32gui.CreateWindow(
                self._class_atom,
                "BCO Contingency Background Indicator",
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                hinst,
                None,
            )
            self._load_icons()
            self._add_or_update_icon(add=True)
            ctypes.windll.user32.SetTimer(self._hwnd, TIMER_REFRESH_ID, TIMER_REFRESH_MS, None)
            self._ready_event.set()
            logger.info("Windows System Tray indicator active.")
            win32gui.PumpMessages()
        except Exception as e:
            logger.warning(f"System Tray message loop terminated with error: {e}")
            self._ready_event.set()
        finally:
            self._remove_icon()
            self._destroy_icons()
            try:
                if self._class_atom:
                    win32gui.UnregisterClass(self._class_atom, hinst)
            except Exception:
                pass
            self._hwnd = None
            self._running = False
