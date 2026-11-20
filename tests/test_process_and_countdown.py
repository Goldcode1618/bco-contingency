"""
Unit tests for hardened Process Manager (two-stage WM_CLOSE -> grace -> terminate)
and dynamic GUI Countdown formatting helpers.
"""

import json
import pytest
from unittest.mock import MagicMock, patch

from src.process_manager import (
    is_system_account,
    load_whitelist,
    _wait_and_terminate_stubborn,
    mitigate_processes,
)
from src.gui_countdown import format_speech_text, format_subtitle_for_reason


class TestProcessManagerHardening:
    def test_is_system_account_filters_core_accounts(self):
        assert is_system_account(r"NT AUTHORITY\SYSTEM") is True
        assert is_system_account(r"NT AUTHORITY\LOCAL SERVICE") is True
        assert is_system_account(r"NT AUTHORITY\NETWORK SERVICE") is True
        assert is_system_account(None) is True
        assert is_system_account(r"DESKTOP\ahmad") is False

    def test_whitelist_protects_critical_windows_and_bco_launchers(self):
        wl = load_whitelist()
        for expected in (
            "lsaiso.exe",
            "ngciso.exe",
            "mpdefendercoreservice.exe",
            "startmenuexperiencehost.exe",
            "shellexperiencehost.exe",
            "dllhost.exe",
            "windowsterminal.exe",
            "wscript.exe",
            "pythonw.exe",
            "python3.12.exe",
            "pythonw3.12.exe",
        ):
            assert expected in wl, f"Expected {expected} to be whitelisted"

    def test_wait_and_terminate_stubborn_two_stage_escalation(self):
        # 1. Dry-run never terminates
        res_dry = _wait_and_terminate_stubborn([{"pid": 99999, "name": "dummy.exe"}], grace_period_sec=0.05, dry_run=True)
        assert res_dry == []

        # 2. Live execution terminates only stubborn PIDs still alive after grace
        mock_proc = MagicMock()
        mock_proc.is_running.return_value = True
        with patch("src.process_manager.psutil.pid_exists", side_effect=[True, True]), \
             patch("src.process_manager.psutil.Process", return_value=mock_proc):
            escalated = _wait_and_terminate_stubborn(
                [{"pid": 12345, "name": "stubborn.exe"}],
                grace_period_sec=0.0,
                dry_run=False,
            )
        assert len(escalated) == 1
        assert escalated[0]["pid"] == 12345
        mock_proc.terminate.assert_called_once()

    def test_mitigate_processes_skips_headless_and_system_when_windowed_only(self):
        headless_proc = MagicMock()
        headless_proc.info = {"pid": 5001, "name": "headless_helper.exe", "username": r"PC\ahmad"}

        system_proc = MagicMock()
        system_proc.info = {"pid": 5002, "name": "some_svc.exe", "username": r"NT AUTHORITY\SYSTEM"}

        windowed_proc = MagicMock()
        windowed_proc.info = {"pid": 5003, "name": "notepad_custom.exe", "username": r"PC\ahmad"}

        def fake_hwnds(pid):
            return [10101] if pid == 5003 else []

        with patch("src.process_manager.psutil.process_iter", return_value=[headless_proc, system_proc, windowed_proc]), \
             patch("src.process_manager.get_hwnds_for_pid", side_effect=fake_hwnds), \
             patch("src.process_manager.win32gui.GetWindowText", return_value="Notes"):
            summary = mitigate_processes(dry_run=True, grace_period_sec=0.0, windowed_only=True)

        assert summary["mitigated_count"] == 1
        assert summary["skipped_headless_count"] == 1
        assert summary["mitigated_processes"][0]["name"] == "notepad_custom.exe"


class TestCountdownDynamicFormatting:
    def test_format_speech_text_matches_duration(self):
        assert "tiga detik" in format_speech_text(3)
        assert "lima detik" in format_speech_text(5)
        assert "sepuluh detik" in format_speech_text(10)
        assert "12 detik" in format_speech_text(12)

    def test_format_subtitle_for_reason_distinguishes_paths(self):
        sub_a = format_subtitle_for_reason("FAST_PATH_MAINS_FAIL_PACKET")
        assert "Fast-Path" in sub_a
        sub_b = format_subtitle_for_reason("PATH_B_DUAL_LINK_FAILURE")
        assert "timeout jaringan" in sub_b
        sub_sim = format_subtitle_for_reason("SIMULATED_BLACKOUT_TEST")
        assert "Simulasi" in sub_sim

    def test_countdown_modal_stop_daemon_kill_switch(self):
        from src.gui_countdown import CountdownModal
        with patch("src.gui_countdown.tk.Tk") as mock_tk, \
             patch("src.gui_countdown.tkfont.Font"), \
             patch("src.gui_countdown.tk.Label"), \
             patch("src.gui_countdown.tk.Button"):
            mock_root = MagicMock()
            mock_root.winfo_screenwidth.return_value = 1920
            mock_root.winfo_screenheight.return_value = 1080
            mock_tk.return_value = mock_root

            modal = CountdownModal(countdown_seconds=10, vocal_alert=False)
            modal.stop_daemon()
            assert modal.is_aborted is True
            assert modal.result == "STOP_DAEMON"
            mock_root.destroy.assert_called_once()
