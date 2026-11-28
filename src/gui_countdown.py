"""
BCO Subsystem: Admin Presence Confirmation & Countdown Modal (gui_countdown.py)
Compact Windows UAC-style bottom-right notification card with fail-safe auto-execution,
lightweight non-blocking beep alert, accidental keystroke guard, and Proxmox/headless safety.
"""

import ctypes
import logging
import sys
import threading
import tkinter as tk
from tkinter import font as tkfont
from typing import Any, Callable, Dict, Optional, Tuple

try:
    import winsound
except ImportError:
    winsound = None

logger = logging.getLogger("BCO.CountdownModal")
if not logger.handlers:
    logging.basicConfig(level=logging.INFO, format="[%(asctime)s] [%(levelname)s] %(message)s")

POPUP_WIDTH = 440
POPUP_HEIGHT = 265
POPUP_MARGIN = 16
SPI_GETWORKAREA = 0x0030
VALID_POPUP_POSITIONS = ("bottom_right", "center")

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002
INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
HWND_BROADCAST = 0xFFFF
WM_SYSCOMMAND = 0x0112
SC_MONITORPOWER = 0xF170
SMTO_ABORTIFHUNG = 0x0002
DISPLAY_WAKE_TIMEOUT_MS = 250


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", ctypes.c_ulong),
        ("wParamL", ctypes.c_ushort),
        ("wParamH", ctypes.c_ushort),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_ulong),
        ("union", _INPUT_UNION),
    ]


def wake_display_for_alert() -> Dict[str, Any]:
    """
    Triple-layer non-blocking Win32 display wake before showing the presence countdown card.
    Returns diagnostic flags and never raises so blackout mitigation is never blocked.
    """
    result: Dict[str, Any] = {
        "supported": False,
        "execution_state_set": False,
        "send_input_events": 0,
        "monitor_power_sent": False,
        "errors": [],
    }
    if sys.platform != "win32":
        return result

    result["supported"] = True

    try:
        prev = ctypes.windll.kernel32.SetThreadExecutionState(
            ES_CONTINUOUS | ES_DISPLAY_REQUIRED | ES_SYSTEM_REQUIRED
        )
        result["execution_state_set"] = bool(prev)
    except Exception as exc:
        result["errors"].append(f"SetThreadExecutionState:{type(exc).__name__}:{exc}")

    try:
        inputs = (_INPUT * 2)()
        inputs[0].type = INPUT_MOUSE
        inputs[0].union.mi.dx = 1
        inputs[0].union.mi.dy = 0
        inputs[0].union.mi.dwFlags = MOUSEEVENTF_MOVE
        inputs[1].type = INPUT_MOUSE
        inputs[1].union.mi.dx = -1
        inputs[1].union.mi.dy = 0
        inputs[1].union.mi.dwFlags = MOUSEEVENTF_MOVE
        sent = ctypes.windll.user32.SendInput(2, ctypes.byref(inputs), ctypes.sizeof(_INPUT))
        result["send_input_events"] = int(sent)
    except Exception as exc:
        result["errors"].append(f"SendInput:{type(exc).__name__}:{exc}")

    try:
        res_val = ctypes.c_size_t(0)
        ok = ctypes.windll.user32.SendMessageTimeoutW(
            ctypes.c_void_p(HWND_BROADCAST),
            ctypes.c_uint(WM_SYSCOMMAND),
            ctypes.c_size_t(SC_MONITORPOWER),
            ctypes.c_ssize_t(-1),
            ctypes.c_uint(SMTO_ABORTIFHUNG),
            ctypes.c_uint(DISPLAY_WAKE_TIMEOUT_MS),
            ctypes.byref(res_val),
        )
        result["monitor_power_sent"] = bool(ok)
    except Exception as exc:
        result["errors"].append(f"SendMessageTimeoutW:{type(exc).__name__}:{exc}")

    logger.info(
        "Display wake attempted before countdown "
        f"(exec_state={result['execution_state_set']}, "
        f"send_input={result['send_input_events']}, "
        f"monitor_power={result['monitor_power_sent']}, "
        f"errors={len(result['errors'])})"
    )
    return result


def release_display_wake() -> bool:
    """Clears thread ES_DISPLAY_REQUIRED state after the countdown modal finishes."""
    if sys.platform != "win32":
        return False
    try:
        res = ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
        return bool(res)
    except Exception as exc:
        logger.debug(f"Failed to release display wake state: {exc}")
        return False


def format_subtitle_for_reason(trigger_reason: str = "") -> str:
    """Returns a user-friendly countdown subtitle matching the trigger path."""
    reason_upper = str(trigger_reason or "").upper()
    if "MAINS_FAIL" in reason_upper or "PATH_A" in reason_upper:
        return "Listrik PLN terputus (Fast-Path Sensor ADC). Apakah Admin sedang di sini?"
    if "SIMULATED" in reason_upper:
        return "Simulasi pemadaman listrik aktif. Apakah Admin sedang di sini?"
    if "PATH_C" in reason_upper:
        return "Sensor BCO terdeteksi OFFLINE (Router masih online). Apakah Admin sedang di sini?"
    if "PATH_B" in reason_upper or "TIMEOUT" in reason_upper:
        return "Denyut listrik terputus & timeout jaringan terverifikasi. Apakah Admin sedang di sini?"
    return "Sensor BCO terdeteksi OFFLINE. Apakah Admin sedang di sini?"


def format_speech_text(countdown_seconds: int) -> str:
    """Builds the dynamic Indonesian announcement text matching countdown duration."""
    indo_numbers = {
        1: "satu",
        2: "dua",
        3: "tiga",
        4: "empat",
        5: "lima",
        6: "enam",
        7: "tujuh",
        8: "delapan",
        9: "sembilan",
        10: "sepuluh",
        15: "lima belas",
        20: "dua puluh",
        30: "tiga puluh",
    }
    dur_word = indo_numbers.get(int(countdown_seconds), str(countdown_seconds))
    return f"Peringatan! Pemadaman listrik terdeteksi. Prosedur darurat dimulai dalam {dur_word} detik."


def get_work_area(screen_w: int, screen_h: int) -> Tuple[int, int, int, int]:
    """
    Returns (left, top, right, bottom) of the usable desktop work area excluding the Taskbar.
    Uses Win32 SPI_GETWORKAREA only on Windows with DPI-scaling normalization and safe fallback.
    """
    safe_w = max(1, int(screen_w))
    safe_h = max(1, int(screen_h))
    fallback = (0, 0, safe_w, max(0, safe_h - 48))

    if sys.platform != "win32":
        return fallback

    try:
        user32 = ctypes.windll.user32
        rect = _RECT()
        ok = user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0)
        if not ok:
            return fallback

        left = int(rect.left)
        top = int(rect.top)
        right = int(rect.right)
        bottom = int(rect.bottom)
        if right <= left or bottom <= top:
            return fallback

        # Normalize physical pixel coordinates to Tkinter logical screen coordinates under DPI scaling
        if right > safe_w or bottom > safe_h:
            phys_w = int(user32.GetSystemMetrics(0))
            phys_h = int(user32.GetSystemMetrics(1))
            if phys_w > 0 and phys_h > 0:
                scale_x = safe_w / float(phys_w)
                scale_y = safe_h / float(phys_h)
                left = int(round(left * scale_x))
                right = int(round(right * scale_x))
                top = int(round(top * scale_y))
                bottom = int(round(bottom * scale_y))

        left = max(0, min(left, safe_w))
        top = max(0, min(top, safe_h))
        right = max(left + 1, min(right, safe_w))
        bottom = max(top + 1, min(bottom, safe_h))
        return (left, top, right, bottom)
    except Exception:
        return fallback


def compute_popup_geometry(
    width: int,
    height: int,
    screen_w: int,
    screen_h: int,
    position: str = "bottom_right",
    margin: int = POPUP_MARGIN,
) -> Tuple[int, int]:
    """Computes clamped (x, y) window coordinates for bottom-right corner or centered placement."""
    safe_w = max(1, int(screen_w))
    safe_h = max(1, int(screen_h))
    pos = str(position or "bottom_right").strip().lower()

    if pos == "center":
        x = max(0, (safe_w - width) // 2)
        y = max(0, (safe_h - height) // 2)
        return (x, y)

    work_left, work_top, work_right, work_bottom = get_work_area(safe_w, safe_h)
    max_x = max(work_left, min(work_right, safe_w) - width)
    max_y = max(work_top, min(work_bottom, safe_h) - height)

    x = work_right - width - margin
    y = work_bottom - height - margin
    x = max(work_left, min(x, max_x))
    y = max(work_top, min(y, max_y))
    return (x, y)


class CountdownModal:
    """
    UAC-style bottom-right Admin Presence Confirmation card with fail-safe auto-execution.
    """

    def __init__(
        self,
        countdown_seconds: int = 15,
        vocal_alert: bool = False,
        trigger_reason: str = "",
        recovery_check_fn: Optional[Callable[[], bool]] = None,
        stop_check_fn: Optional[Callable[[], bool]] = None,
        position: str = "bottom_right",
    ):
        self.countdown_seconds = max(1, int(countdown_seconds))
        self.remaining_seconds = self.countdown_seconds
        self.vocal_alert = bool(vocal_alert)
        self.trigger_reason = trigger_reason
        self.recovery_check_fn = recovery_check_fn
        self.stop_check_fn = stop_check_fn
        self.position = position if position in VALID_POPUP_POSITIONS else "bottom_right"
        self.result = "EXPIRED"
        self.is_aborted = False

        self.root = tk.Tk()
        self.root.title("BCO — Konfirmasi Kehadiran Admin")
        self.root.geometry(f"{POPUP_WIDTH}x{POPUP_HEIGHT}")
        self.root.resizable(False, False)
        self.root.configure(bg="#18181B")
        self.root.attributes("-topmost", True)

        self._position_window(POPUP_WIDTH, POPUP_HEIGHT)

        # Guard against accidental typing (<Space>, <Return>, <Escape>) while admin works in another window
        for noop_seq in ("<space>", "<Return>", "<KP_Enter>", "<Escape>"):
            self.root.bind(noop_seq, self._ignore_key)

        # Deliberate shortcuts only
        self.root.bind("<Alt-y>", lambda event: self.cancel_contingency())
        self.root.bind("<Alt-Y>", lambda event: self.cancel_contingency())
        self.root.bind("<Alt-n>", lambda event: self.execute_now())
        self.root.bind("<Alt-N>", lambda event: self.execute_now())
        self.root.bind("<Control-q>", lambda event: self.stop_daemon())
        self.root.bind("<Control-Q>", lambda event: self.stop_daemon())

        # Deterministic close-button lock so WM_DELETE_WINDOW never leaves an ambiguous state
        self.root.protocol("WM_DELETE_WINDOW", self._on_close_attempt)

        self._build_widgets()
        try:
            self.root.lift()
        except Exception:
            pass

    def _ignore_key(self, event=None) -> str:
        """Explicitly absorbs accidental keystrokes without altering modal state."""
        return "break"

    def _on_close_attempt(self) -> None:
        """Locks window close button ('X') deterministically during presence confirmation."""
        logger.debug("Ignored window close (WM_DELETE_WINDOW) during admin presence confirmation.")

    def _position_window(self, width: int, height: int) -> None:
        self.root.update_idletasks()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x, y = compute_popup_geometry(width, height, sw, sh, position=self.position)
        self.root.geometry(f"{width}x{height}+{x}+{y}")

    def _build_widgets(self) -> None:
        # Top UAC-style warning header strip
        header_bg = "#D97706"
        self.header_frame = tk.Frame(self.root, bg=header_bg, height=40)
        self.header_frame.pack(fill=tk.X)

        title_font = tkfont.Font(family="Segoe UI", size=10, weight="bold")
        self.lbl_title = tk.Label(
            self.header_frame,
            text="\U0001F6E1  BCO — Konfirmasi Kehadiran Admin",
            bg=header_bg,
            fg="#FFFFFF",
            font=title_font,
            anchor="w",
            padx=12,
            pady=8,
        )
        self.lbl_title.pack(fill=tk.X)

        # Main card body
        body_frame = tk.Frame(self.root, bg="#18181B", padx=14, pady=10)
        body_frame.pack(fill=tk.BOTH, expand=True)

        desc_font = tkfont.Font(family="Segoe UI", size=9, weight="bold")
        lbl_desc = tk.Label(
            body_frame,
            text=format_subtitle_for_reason(self.trigger_reason),
            bg="#18181B",
            fg="#F4F4F5",
            font=desc_font,
            justify=tk.LEFT,
            wraplength=POPUP_WIDTH - 32,
            anchor="w",
        )
        lbl_desc.pack(fill=tk.X, pady=(0, 6))

        # Timer + status line
        timer_row = tk.Frame(body_frame, bg="#18181B")
        timer_row.pack(fill=tk.X, pady=(2, 4))

        sub_font = tkfont.Font(family="Segoe UI", size=8)
        lbl_auto_note = tk.Label(
            timer_row,
            text="Otomatis save, tutup aplikasi & shutdown dalam:",
            bg="#18181B",
            fg="#A1A1AA",
            font=sub_font,
            anchor="w",
        )
        lbl_auto_note.pack(side=tk.LEFT)

        digit_font = tkfont.Font(family="Consolas", size=14, weight="bold")
        self.lbl_timer = tk.Label(
            timer_row,
            text=f"{self.remaining_seconds} dtk",
            bg="#18181B",
            fg="#F59E0B",
            font=digit_font,
            anchor="e",
        )
        self.lbl_timer.pack(side=tk.RIGHT)

        # Lightweight progress bar
        self.progress_width = POPUP_WIDTH - 28
        self.progress_track = tk.Frame(body_frame, bg="#27272A", height=8, width=self.progress_width)
        self.progress_track.pack(fill=tk.X, pady=(0, 12))
        self.progress_fill = tk.Frame(self.progress_track, bg="#D97706", height=8, width=self.progress_width)
        self.progress_fill.place(x=0, y=0, height=8, width=self.progress_width)

        # Side-by-side UAC-style action buttons (takefocus=0 prevents Enter/Space accidental trigger)
        btn_row = tk.Frame(body_frame, bg="#18181B")
        btn_row.pack(fill=tk.X, pady=(2, 8))

        btn_font = tkfont.Font(family="Segoe UI", size=9, weight="bold")
        self.btn_abort = tk.Button(
            btn_row,
            text="Ya, Saya di Sini (Manual)",
            bg="#2563EB",
            fg="#FFFFFF",
            activebackground="#1D4ED8",
            activeforeground="#FFFFFF",
            font=btn_font,
            padx=10,
            pady=7,
            relief=tk.FLAT,
            takefocus=0,
            cursor="hand2",
            command=self.cancel_contingency,
        )
        self.btn_abort.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))

        self.btn_execute_now = tk.Button(
            btn_row,
            text="Tidak, Jalankan Sekarang",
            bg="#DC2626",
            fg="#FFFFFF",
            activebackground="#B91C1C",
            activeforeground="#FFFFFF",
            font=btn_font,
            padx=10,
            pady=7,
            relief=tk.FLAT,
            takefocus=0,
            cursor="hand2",
            command=self.execute_now,
        )
        self.btn_execute_now.pack(side=tk.RIGHT, fill=tk.X, expand=True, padx=(6, 0))

        # Footer stacked cleanly on two compact rows so all widgets fit within POPUP_WIDTH
        hint_font = tkfont.Font(family="Segoe UI", size=8)
        lbl_hint = tk.Label(
            body_frame,
            text="Alt+Y: Manual  |  Alt+N: Jalankan  |  Timeout: Auto",
            bg="#18181B",
            fg="#71717A",
            font=hint_font,
            anchor="w",
        )
        lbl_hint.pack(fill=tk.X, pady=(0, 4))

        stop_row = tk.Frame(body_frame, bg="#18181B")
        stop_row.pack(fill=tk.X, side=tk.BOTTOM)

        stop_font = tkfont.Font(family="Segoe UI", size=8, weight="bold")
        self.btn_stop_daemon = tk.Button(
            stop_row,
            text="Matikan Daemon (Ctrl+Q)",
            bg="#27272A",
            fg="#F87171",
            activebackground="#3F3F46",
            activeforeground="#FCA5A5",
            font=stop_font,
            padx=8,
            pady=3,
            relief=tk.FLAT,
            takefocus=0,
            cursor="hand2",
            command=self.stop_daemon,
        )
        self.btn_stop_daemon.pack(side=tk.RIGHT)

    def _beep_worker(self, freq: int = 1100, duration_ms: int = 120) -> None:
        """Play short non-blocking system alert beep on Windows (zero COM/SAPI)."""
        if winsound:
            try:
                winsound.Beep(freq, duration_ms)
            except Exception:
                pass

    def cancel_contingency(self) -> None:
        """Admin confirmed presence: cancel save/endtask/shutdown and resume monitoring."""
        if not self.is_aborted:
            self.is_aborted = True
            self.result = "CANCELLED"
            logger.info("Admin confirmed presence (Manual Override): cancelling mitigation pipeline.")
            self.root.destroy()

    def execute_now(self) -> None:
        """Admin declined manual takeover: trigger save/endtask/shutdown immediately."""
        if not self.is_aborted:
            self.is_aborted = True
            self.result = "EXECUTE_NOW"
            logger.warning("Admin selected immediate autonomous execution (EXECUTE_NOW).")
            self.root.destroy()

    def stop_daemon(self) -> None:
        """Triggered when user clicks the manual daemon kill-switch."""
        if not self.is_aborted:
            self.is_aborted = True
            self.result = "STOP_DAEMON"
            logger.warning("Full daemon termination requested by user via GUI kill-switch.")
            self.root.destroy()

    def _poll_external_signals(self) -> None:
        """Polls external stop flag or sensor recovery every 250ms during countdown."""
        if self.is_aborted:
            return
        try:
            if self.stop_check_fn and self.stop_check_fn():
                logger.warning("External stop signal detected during countdown. Closing modal.")
                self.stop_daemon()
                return
            if self.recovery_check_fn and self.recovery_check_fn():
                logger.info("Sentry/Mains recovery detected during countdown! Auto-cancelling.")
                self.is_aborted = True
                self.result = "AUTO_CANCELLED_RECOVERED"
                self.root.destroy()
                return
        except Exception as e:
            logger.debug(f"Countdown signal poll error: {e}")
        self.root.after(250, self._poll_external_signals)

    def _tick(self) -> None:
        """1-second timer loop with urgency color transition and progress bar update."""
        if self.is_aborted:
            return

        if self.remaining_seconds > 0:
            self.lbl_timer.config(text=f"{self.remaining_seconds} dtk")
            ratio = max(0.0, min(1.0, self.remaining_seconds / float(self.countdown_seconds)))
            bar_w = max(0, int(round(self.progress_width * ratio)))

            if self.remaining_seconds <= 3:
                urgent_red = "#DC2626"
                self.header_frame.config(bg=urgent_red)
                self.lbl_title.config(bg=urgent_red)
                self.lbl_timer.config(fg="#EF4444")
                self.progress_fill.config(bg=urgent_red)
                threading.Thread(target=self._beep_worker, args=(1400, 90), daemon=True).start()
            elif self.remaining_seconds <= 6:
                self.lbl_timer.config(fg="#F97316")

            self.progress_fill.place(x=0, y=0, height=8, width=bar_w)
            self.remaining_seconds -= 1
            self.root.after(1000, self._tick)
        else:
            self.lbl_timer.config(text="0 dtk", fg="#EF4444")
            self.progress_fill.place(x=0, y=0, height=8, width=0)
            self.result = "EXPIRED"
            logger.info("Presence countdown expired with no response. Triggering mitigation cascade.")
            self.root.after(150, self.root.destroy)

    def run(self) -> str:
        """
        Starts countdown card and always returns one of:
        'CANCELLED', 'EXECUTE_NOW', 'STOP_DAEMON', 'AUTO_CANCELLED_RECOVERED', or 'EXPIRED'.
        """
        threading.Thread(target=self._beep_worker, args=(1100, 120), daemon=True).start()

        if self.recovery_check_fn or self.stop_check_fn:
            self.root.after(250, self._poll_external_signals)
        self.root.after(1000, self._tick)
        self.root.mainloop()

        valid_results = (
            "CANCELLED",
            "EXECUTE_NOW",
            "STOP_DAEMON",
            "AUTO_CANCELLED_RECOVERED",
            "EXPIRED",
        )
        return self.result if self.result in valid_results else "EXPIRED"


def run_countdown_modal(
    countdown_seconds: int = 15,
    vocal_alert: bool = False,
    trigger_reason: str = "",
    recovery_check_fn: Optional[Callable[[], bool]] = None,
    stop_check_fn: Optional[Callable[[], bool]] = None,
    position: str = "bottom_right",
    wake_display: bool = True,
) -> str:
    """
    Fail-safe wrapper to invoke the admin presence confirmation popup.
    Optionally wakes a turned-off Windows display before presenting the modal and
    always releases ES_DISPLAY_REQUIRED in a finally block on the same thread.
    On any GUI failure (TclError, headless session, missing display), logs a warning
    and falls back to 'EXPIRED' so blackout mitigation still executes.
    """
    display_wake_engaged = False
    if wake_display:
        wake_display_for_alert()
        display_wake_engaged = True
    try:
        modal = CountdownModal(
            countdown_seconds=countdown_seconds,
            vocal_alert=vocal_alert,
            trigger_reason=trigger_reason,
            recovery_check_fn=recovery_check_fn,
            stop_check_fn=stop_check_fn,
            position=position,
        )
        return modal.run()
    except Exception as exc:
        logger.warning(
            f"Countdown GUI failed ({type(exc).__name__}: {exc}); falling back to EXPIRED for fail-safe mitigation."
        )
        return "EXPIRED"
    finally:
        if display_wake_engaged:
            release_display_wake()


if __name__ == "__main__":
    test_secs = 3 if "--quick" in sys.argv else 5
    print(f"--- Launching UAC-Style Presence Popup Test ({test_secs}s, bottom_right) ---")
    res = run_countdown_modal(countdown_seconds=test_secs, vocal_alert=False, position="bottom_right")
    print(f"Result: {res}")
