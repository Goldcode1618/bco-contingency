"""
BCO Subsystem: Audio-Visual Countdown Modal (gui_countdown.py)
Interactive Always-on-Top countdown window with SAPI vocal alerts and user abort hotkeys.
"""

import sys
import time
import threading
import logging
import tkinter as tk
from tkinter import font as tkfont
from typing import Callable, Optional

try:
    import winsound
except ImportError:
    winsound = None

import pythoncom
import win32com.client

logger = logging.getLogger("BCO.CountdownModal")
if not logger.handlers:
    logging.basicConfig(level=logging.INFO, format="[%(asctime)s] [%(levelname)s] %(message)s")


def format_subtitle_for_reason(trigger_reason: str = "") -> str:
    """Returns a user-friendly countdown subtitle matching the trigger path."""
    reason_upper = str(trigger_reason or "").upper()
    if "MAINS_FAIL" in reason_upper or "PATH_A" in reason_upper:
        return "Listrik PLN terputus (Terverifikasi Fast-Path Sensor ADC).\nProsedur penyelamatan data dan mitigasi sistem akan dimulai:"
    if "SIMULATED" in reason_upper:
        return "Simulasi pemadaman listrik aktif.\nProsedur penyelamatan data dan mitigasi sistem akan dimulai:"
    if "PATH_C" in reason_upper:
        return "Perangkat sensor ESP32 terputus & terverifikasi offline (Router masih online).\nProsedur penyelamatan data dan mitigasi sistem akan dimulai:"
    if "PATH_B" in reason_upper or "TIMEOUT" in reason_upper:
        return "Denyut listrik terputus & timeout jaringan terverifikasi.\nProsedur penyelamatan data dan mitigasi sistem akan dimulai:"
    return "Pemadaman listrik terdeteksi.\nProsedur penyelamatan data dan mitigasi sistem akan dimulai:"


def format_speech_text(countdown_seconds: int) -> str:
    """Builds the dynamic SAPI Indonesian announcement matching countdown duration."""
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


class CountdownModal:
    """
    Always-on-top modal GUI with audio announcement and countdown timer.
    """
    def __init__(
        self,
        countdown_seconds: int = 10,
        vocal_alert: bool = True,
        trigger_reason: str = "",
        recovery_check_fn: Optional[Callable[[], bool]] = None,
        stop_check_fn: Optional[Callable[[], bool]] = None,
    ):
        self.countdown_seconds = countdown_seconds
        self.remaining_seconds = countdown_seconds
        self.vocal_alert = vocal_alert
        self.trigger_reason = trigger_reason
        self.recovery_check_fn = recovery_check_fn
        self.stop_check_fn = stop_check_fn
        self.result = "EXPIRED"  # Default if timer elapses
        self.is_aborted = False
        
        self.root = tk.Tk()
        self.root.title("BLACKOUT CONTINGENCY ORCHESTRATOR")
        self.root.geometry("560x430")
        self.root.resizable(False, False)
        self.root.configure(bg="#121212")
        
        # Show above current window initially, then release topmost to never hijack keyboard focus
        self.root.attributes("-topmost", True)
        self.root.after(300, lambda: self._release_topmost())
        
        # Center on screen
        self._center_window(560, 430)
        
        # Bind keyboard interrupts
        self.root.bind("<space>", lambda event: self.cancel_contingency())
        self.root.bind("<Escape>", lambda event: self.cancel_contingency())
        self.root.bind("<Control-q>", lambda event: self.stop_daemon())
        self.root.bind("<Control-Q>", lambda event: self.stop_daemon())
        self.root.protocol("WM_DELETE_WINDOW", self.cancel_contingency)
        
        self._build_widgets()

    def _release_topmost(self):
        try:
            self.root.attributes("-topmost", False)
        except Exception:
            pass
        
    def _center_window(self, width: int, height: int):
        self.root.update_idletasks()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = (sw // 2) - (width // 2)
        y = (sh // 2) - (height // 2)
        self.root.geometry(f"{width}x{height}+{x}+{y}")
        
    def _build_widgets(self):
        # Banner Title
        title_font = tkfont.Font(family="Segoe UI", size=15, weight="bold")
        lbl_title = tk.Label(
            self.root,
            text="PERINGATAN: PEMADAMAN LISTRIK TERDETEKSI",
            bg="#e74c3c",
            fg="#ffffff",
            font=title_font,
            pady=10
        )
        lbl_title.pack(fill=tk.X)
        
        # Subtitle info
        desc_font = tkfont.Font(family="Segoe UI", size=10)
        lbl_desc = tk.Label(
            self.root,
            text=format_subtitle_for_reason(self.trigger_reason),
            bg="#121212",
            fg="#cccccc",
            font=desc_font,
            pady=8
        )
        lbl_desc.pack()
        
        # Countdown Digit
        digit_font = tkfont.Font(family="Consolas", size=54, weight="bold")
        self.lbl_timer = tk.Label(
            self.root,
            text=str(self.remaining_seconds),
            bg="#121212",
            fg="#f39c12",
            font=digit_font
        )
        self.lbl_timer.pack(pady=5)
        
        # Abort Button
        btn_font = tkfont.Font(family="Segoe UI", size=12, weight="bold")
        self.btn_abort = tk.Button(
            self.root,
            text="BATALKAN / TUNDA (Spasi / Esc)",
            bg="#27ae60",
            fg="#ffffff",
            activebackground="#2ecc71",
            activeforeground="#ffffff",
            font=btn_font,
            padx=20,
            pady=10,
            cursor="hand2",
            command=self.cancel_contingency
        )
        self.btn_abort.pack(pady=(12, 6))
        self.btn_abort.focus_set()

        # Hard Kill-Switch Button to stop the daemon completely
        stop_font = tkfont.Font(family="Segoe UI", size=10, weight="bold")
        self.btn_stop_daemon = tk.Button(
            self.root,
            text="MATIKAN DAEMON SEPENUHNYA (Ctrl+Q)",
            bg="#c0392b",
            fg="#ffffff",
            activebackground="#e74c3c",
            activeforeground="#ffffff",
            font=stop_font,
            padx=16,
            pady=8,
            cursor="hand2",
            command=self.stop_daemon
        )
        self.btn_stop_daemon.pack(pady=(4, 10))
        
        # Footer Hint
        hint_font = tkfont.Font(family="Segoe UI", size=9)
        lbl_hint = tk.Label(
            self.root,
            text="Pilih Batalkan untuk menunda, atau Matikan Daemon untuk menghentikan program.",
            bg="#121212",
            fg="#777777",
            font=hint_font
        )
        lbl_hint.pack(side=tk.BOTTOM, pady=6)
        
    def _speech_worker(self):
        """Asynchronous voice warning via Windows SAPI."""
        try:
            pythoncom.CoInitialize()
            speaker = win32com.client.Dispatch("SAPI.SpVoice")
            speaker.Volume = 100
            # SAPI 1 = SVSFlagsAsync (non-blocking)
            text = format_speech_text(self.countdown_seconds)
            speaker.Speak(text, 1)
        except Exception as e:
            logger.warning(f"Voice synthesizer error: {e}")
        finally:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass
                
    def _beep_worker(self):
        """Play quick alert tone on Windows."""
        if winsound:
            try:
                winsound.Beep(1200, 150)
            except Exception:
                pass
                
    def cancel_contingency(self):
        """Triggered when user cancels emergency shutdown."""
        if not self.is_aborted:
            self.is_aborted = True
            self.result = "CANCELLED"
            logger.info("Contingency manually cancelled by user.")
            self.root.destroy()

    def stop_daemon(self):
        """Triggered when user clicks the manual daemon kill-switch."""
        if not self.is_aborted:
            self.is_aborted = True
            self.result = "STOP_DAEMON"
            logger.warning("Full daemon termination requested by user via GUI kill-switch.")
            self.root.destroy()
            
    def _poll_external_signals(self):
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

    def _tick(self):
        """1-second timer loop."""
        if self.is_aborted:
            return
            
        if self.remaining_seconds > 0:
            self.lbl_timer.config(text=str(self.remaining_seconds))
            
            # Color transition as urgency increases
            if self.remaining_seconds <= 3:
                self.lbl_timer.config(fg="#e74c3c")
            elif self.remaining_seconds <= 6:
                self.lbl_timer.config(fg="#e67e22")
                
            # Play intermittent beep on odd seconds
            if self.remaining_seconds % 2 != 0:
                threading.Thread(target=self._beep_worker, daemon=True).start()
                
            self.remaining_seconds -= 1
            self.root.after(1000, self._tick)
        else:
            self.lbl_timer.config(text="0", fg="#e74c3c")
            self.result = "EXPIRED"
            logger.info("Countdown expired. Triggering mitigation cascade.")
            self.root.after(200, self.root.destroy)
            
    def run(self) -> str:
        """Start countdown modal and return 'CANCELLED', 'STOP_DAEMON', 'AUTO_CANCELLED_RECOVERED', or 'EXPIRED'."""
        if self.vocal_alert:
            threading.Thread(target=self._speech_worker, daemon=True).start()
            
        if self.recovery_check_fn or self.stop_check_fn:
            self.root.after(250, self._poll_external_signals)
        self.root.after(1000, self._tick)
        self.root.mainloop()
        return self.result


def run_countdown_modal(
    countdown_seconds: int = 10,
    vocal_alert: bool = True,
    trigger_reason: str = "",
    recovery_check_fn: Optional[Callable[[], bool]] = None,
    stop_check_fn: Optional[Callable[[], bool]] = None,
) -> str:
    """Wrapper function to invoke the countdown modal."""
    modal = CountdownModal(
        countdown_seconds=countdown_seconds,
        vocal_alert=vocal_alert,
        trigger_reason=trigger_reason,
        recovery_check_fn=recovery_check_fn,
        stop_check_fn=stop_check_fn,
    )
    return modal.run()


if __name__ == "__main__":
    test_secs = 3 if "--quick" in sys.argv else 5
    print(f"--- Launching GUI Countdown Test ({test_secs}s) ---")
    res = run_countdown_modal(countdown_seconds=test_secs, vocal_alert=True)
    print(f"Result: {res}")
