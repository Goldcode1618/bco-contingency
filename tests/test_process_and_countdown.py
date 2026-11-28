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
             patch("src.gui_countdown.tk.Frame"), \
             patch("src.gui_countdown.tk.Label"), \
             patch("src.gui_countdown.tk.Button"):
            mock_root = MagicMock()
            mock_root.winfo_screenwidth.return_value = 1920
            mock_root.winfo_screenheight.return_value = 1080
            mock_tk.return_value = mock_root

            modal = CountdownModal(countdown_seconds=15, vocal_alert=False)
            modal.stop_daemon()
            assert modal.is_aborted is True
            assert modal.result == "STOP_DAEMON"
            mock_root.destroy.assert_called_once()

    def test_compute_popup_geometry_bottom_right_and_non_windows_fallback(self):
        from src.gui_countdown import (
            POPUP_HEIGHT,
            POPUP_MARGIN,
            POPUP_WIDTH,
            compute_popup_geometry,
            get_work_area,
        )

        # 1. Non-Windows (e.g. Linux / Proxmox host) falls back cleanly without Win32 calls
        with patch("src.gui_countdown.sys.platform", "linux"):
            wa = get_work_area(1920, 1080)
            assert wa == (0, 0, 1920, 1032)
            x, y = compute_popup_geometry(POPUP_WIDTH, POPUP_HEIGHT, 1920, 1080, position="bottom_right")
            assert x == 1920 - POPUP_WIDTH - POPUP_MARGIN
            assert y == 1032 - POPUP_HEIGHT - POPUP_MARGIN

        # 2. Windows SPI_GETWORKAREA mocked (1920x1040 excluding 40px taskbar)
        fake_user32 = MagicMock()

        def fake_spi(action, param, rect_ptr, winini):
            rect = rect_ptr._obj
            rect.left = 0
            rect.top = 0
            rect.right = 1920
            rect.bottom = 1040
            return 1

        fake_user32.SystemParametersInfoW.side_effect = fake_spi
        with patch("src.gui_countdown.sys.platform", "win32"), \
             patch("src.gui_countdown.ctypes.windll", create=True) as mock_windll:
            mock_windll.user32 = fake_user32
            x, y = compute_popup_geometry(POPUP_WIDTH, POPUP_HEIGHT, 1920, 1080, position="bottom_right")
        assert (x, y) == (1920 - POPUP_WIDTH - POPUP_MARGIN, 1040 - POPUP_HEIGHT - POPUP_MARGIN)

        # 3. DPI scaling normalization & clamping when physical > logical Tkinter screen
        def fake_spi_scaled(action, param, rect_ptr, winini):
            rect = rect_ptr._obj
            rect.left = 0
            rect.top = 0
            rect.right = 2880
            rect.bottom = 1560
            return 1

        fake_user32.SystemParametersInfoW.side_effect = fake_spi_scaled
        fake_user32.GetSystemMetrics.side_effect = [2880, 1620]
        with patch("src.gui_countdown.sys.platform", "win32"), \
             patch("src.gui_countdown.ctypes.windll", create=True) as mock_windll:
            mock_windll.user32 = fake_user32
            x, y = compute_popup_geometry(POPUP_WIDTH, POPUP_HEIGHT, 1920, 1080, position="bottom_right")
        assert (x, y) == (1920 - POPUP_WIDTH - POPUP_MARGIN, 1040 - POPUP_HEIGHT - POPUP_MARGIN)

    def test_countdown_modal_yes_no_and_accidental_key_close_guard(self):
        from src.gui_countdown import CountdownModal

        with patch("src.gui_countdown.tk.Tk") as mock_tk, \
             patch("src.gui_countdown.tkfont.Font"), \
             patch("src.gui_countdown.tk.Frame"), \
             patch("src.gui_countdown.tk.Label"), \
             patch("src.gui_countdown.tk.Button"):
            mock_root = MagicMock()
            mock_root.winfo_screenwidth.return_value = 1920
            mock_root.winfo_screenheight.return_value = 1080
            mock_tk.return_value = mock_root

            modal = CountdownModal(countdown_seconds=15, vocal_alert=False)

            # Verify <space>, <Return>, <KP_Enter>, <Escape> are bound to _ignore_key and WM_DELETE_WINDOW is locked
            bound_handlers = {call.args[0]: call.args[1] for call in mock_root.bind.call_args_list}
            for seq in ("<space>", "<Return>", "<KP_Enter>", "<Escape>"):
                assert seq in bound_handlers
                assert bound_handlers[seq]() == "break"

            proto_calls = {call.args[0]: call.args[1] for call in mock_root.protocol.call_args_list}
            assert "WM_DELETE_WINDOW" in proto_calls
            proto_calls["WM_DELETE_WINDOW"]()

            assert modal.is_aborted is False
            assert modal.result == "EXPIRED"
            mock_root.destroy.assert_not_called()

            # Explicit YES (Manual) -> CANCELLED
            modal.cancel_contingency()
            assert modal.is_aborted is True
            assert modal.result == "CANCELLED"
            assert mock_root.destroy.call_count == 1

            # Explicit NO (Execute Now) -> EXECUTE_NOW
            modal2 = CountdownModal(countdown_seconds=15, vocal_alert=False)
            modal2.execute_now()
            assert modal2.is_aborted is True
            assert modal2.result == "EXECUTE_NOW"

    def test_run_countdown_modal_tclerror_falls_back_to_expired(self, caplog):
        import logging
        import tkinter as tk
        from src.gui_countdown import run_countdown_modal

        with caplog.at_level(logging.WARNING, logger="BCO.CountdownModal"), \
             patch("src.gui_countdown.CountdownModal", side_effect=tk.TclError("no display name")):
            res = run_countdown_modal(countdown_seconds=15, vocal_alert=False)

        assert res == "EXPIRED"
        assert "falling back to EXPIRED" in caplog.text

    def test_tray_indicator_uses_user32_timer_not_win32gui_settimer(self):
        """Regression test: pywin32 win32gui lacks SetTimer/KillTimer; tray_indicator must use ctypes user32."""
        import inspect
        import src.tray_indicator as ti

        source = inspect.getsource(ti.SystemTrayIndicator)
        assert "win32gui.SetTimer" not in source
        assert "win32gui.KillTimer" not in source
        assert "ctypes.windll.user32.SetTimer" in source
        assert "ctypes.windll.user32.KillTimer" in source

    def test_endtask_targets_loaded_and_do_not_conflict_with_whitelist(self):
        from src.process_manager import load_endtask_targets

        wl = load_whitelist()
        et = load_endtask_targets()
        assert "chrome.exe" in et
        assert "discord.exe" in et
        assert "steam.exe" in et
        assert wl.isdisjoint(et), f"Overlap between whitelist and endtask_targets: {wl & et}"

    def test_mitigate_processes_catches_headless_mandatory_endtask_targets_like_chrome(self):
        chrome_bg = MagicMock()
        chrome_bg.info = {"pid": 6001, "name": "chrome.exe", "username": r"PC\ahmad"}

        discord_tray = MagicMock()
        discord_tray.info = {"pid": 6002, "name": "Discord.exe", "username": r"PC\ahmad"}

        unknown_helper = MagicMock()
        unknown_helper.info = {"pid": 6003, "name": "random_bg_helper.exe", "username": r"PC\ahmad"}

        antigravity_proc = MagicMock()
        antigravity_proc.info = {"pid": 6004, "name": "Antigravity.exe", "username": r"PC\ahmad"}

        with patch("src.process_manager.psutil.process_iter", return_value=[chrome_bg, discord_tray, unknown_helper, antigravity_proc]), \
             patch("src.process_manager.get_hwnds_for_pid", return_value=[]):
            summary = mitigate_processes(dry_run=True, grace_period_sec=0.0, windowed_only=True)

        assert summary["mandatory_endtask_count"] == 2
        assert summary["mitigated_count"] == 2
        assert summary["skipped_headless_count"] == 1
        stages_by_name = {entry["name"]: entry["stage"] for entry in summary["mitigated_processes"]}
        assert stages_by_name == {
            "chrome.exe": "BROWSER_DIRECT_ENDTASK",
            "Discord.exe": "MANDATORY_ENDTASK",
        }

    def test_capture_important_apps_snapshot_detects_browsers_and_render_workloads(self):
        from src.process_manager import capture_important_apps_snapshot

        p_chrome = MagicMock()
        p_chrome.info = {"pid": 7001, "name": "chrome.exe", "memory_info": MagicMock(rss=300 * 1024 * 1024)}
        p_blender = MagicMock()
        p_blender.info = {"pid": 7002, "name": "blender.exe", "memory_info": MagicMock(rss=1200 * 1024 * 1024)}
        p_noise = MagicMock()
        p_noise.info = {"pid": 7003, "name": "random_noise.exe", "memory_info": MagicMock(rss=10 * 1024 * 1024)}

        def fake_hwnds(pid):
            return [901] if pid == 7001 else ([902] if pid == 7002 else [])

        def fake_title(hwnd):
            return "Dashboard - Google Chrome" if hwnd == 901 else "RenderScene.blend - Blender"

        with patch("src.process_manager.psutil.process_iter", return_value=[p_chrome, p_blender, p_noise]), \
             patch("src.process_manager.get_hwnds_for_pid", side_effect=fake_hwnds), \
             patch("src.process_manager.win32gui.GetWindowText", side_effect=fake_title):
            snap = capture_important_apps_snapshot()

        assert snap["total_monitored_apps"] == 2
        assert "blender.exe" in snap["active_render_workloads"]
        assert "chrome.exe" in snap["active_browsers"]
        titles = {a["name"]: a["window_titles"] for a in snap["apps"]}
        assert titles["chrome.exe"] == ["Dashboard - Google Chrome"]
        assert titles["blender.exe"] == ["RenderScene.blend - Blender"]

    def test_browser_safe_chrome_wm_close_uses_extended_grace_period(self):
        chrome_win = MagicMock()
        chrome_win.info = {"pid": 8001, "name": "chrome.exe", "username": r"PC\ahmad"}
        chrome_bg = MagicMock()
        chrome_bg.info = {"pid": 8002, "name": "chrome.exe", "username": r"PC\ahmad"}

        with patch("src.process_manager.psutil.process_iter", return_value=[chrome_win, chrome_bg]), \
             patch("src.process_manager.get_hwnds_for_pid", side_effect=lambda pid: [501] if pid == 8001 else []), \
             patch("src.process_manager.win32gui.GetWindowText", return_value="Work Tab - Google Chrome"), \
             patch("src.process_manager._wait_and_terminate_stubborn", return_value=[]) as mock_wait:
            summary = mitigate_processes(
                dry_run=True,
                grace_period_sec=2.5,
                browser_grace_sec=4.0,
                browser_close_mode="wm_close",
            )

        assert summary["browser_close_mode"] == "wm_close"
        assert summary["browser_graceful_count"] == 1
        assert summary["effective_grace_sec"] == 4.0
        assert mock_wait.call_args.kwargs.get("grace_period_sec") == 4.0

    def test_browser_direct_terminate_mode_skips_wm_close_and_kills_windowed_root_first(self):
        chrome_child = MagicMock()
        chrome_child.info = {"pid": 9001, "name": "chrome.exe", "username": r"PC\ahmad"}
        chrome_root = MagicMock()
        chrome_root.info = {"pid": 9002, "name": "chrome.exe", "username": r"PC\ahmad"}

        # Dry-run check: skips WM_CLOSE, does not extend grace_period_sec to browser_grace_sec
        with patch("src.process_manager.psutil.process_iter", return_value=[chrome_child, chrome_root]), \
             patch("src.process_manager.get_hwnds_for_pid", side_effect=lambda pid: [601] if pid == 9002 else []), \
             patch("src.process_manager.send_graceful_close") as mock_wm_close, \
             patch("src.process_manager._wait_and_terminate_stubborn", return_value=[]) as mock_wait:
            dry_summary = mitigate_processes(
                dry_run=True,
                grace_period_sec=2.5,
                browser_grace_sec=4.0,
                browser_close_mode="terminate",
            )

        mock_wm_close.assert_not_called()
        assert dry_summary["browser_close_mode"] == "terminate"
        assert dry_summary["browser_terminated_count"] == 2
        assert dry_summary["browser_graceful_count"] == 0
        assert dry_summary["effective_grace_sec"] == 2.5
        assert mock_wait.call_args.kwargs.get("grace_period_sec") == 2.5

        # Live execution check: terminates windowed root PID (9002) BEFORE child PID (9001)
        terminated_order = []

        def fake_proc_factory(pid):
            p = MagicMock()
            p.is_running.return_value = True
            p.terminate.side_effect = lambda: terminated_order.append(pid)
            return p

        with patch("src.process_manager.psutil.process_iter", return_value=[chrome_child, chrome_root]), \
             patch("src.process_manager.get_hwnds_for_pid", side_effect=lambda pid: [601] if pid == 9002 else []), \
             patch("src.process_manager.send_graceful_close") as mock_wm_close_live, \
             patch("src.process_manager.psutil.Process", side_effect=fake_proc_factory), \
             patch("src.process_manager.psutil.pid_exists", return_value=False):
            live_summary = mitigate_processes(
                dry_run=False,
                grace_period_sec=0.0,
                browser_close_mode="terminate",
            )

        mock_wm_close_live.assert_not_called()
        assert terminated_order == [9002, 9001]
        assert live_summary["browser_terminated_count"] == 2
        assert live_summary["escalated_terminated_count"] == 2
        assert live_summary["remaining_endtask_count"] == 0

    def test_tray_wm_queryendsession_logs_manual_shutdown_and_returns_1(self, tmp_path):
        from src.tray_indicator import SystemTrayIndicator, WM_QUERYENDSESSION, WM_ENDSESSION

        calls = []
        tray = SystemTrayIndicator(
            get_snapshot_fn=lambda: {},
            on_stop_request=lambda: None,
            log_file_path=str(tmp_path / "bco_daemon.log"),
            icon_dir=str(tmp_path / "icons"),
            history_file_path=str(tmp_path / "bco_history.log"),
            on_os_shutdown=lambda src: calls.append(src),
        )
        res_query = tray._wnd_proc(1234, WM_QUERYENDSESSION, 0, 0)
        res_end = tray._wnd_proc(1234, WM_ENDSESSION, 1, 0)

        assert res_query == 1
        assert res_end == 0
        # Deduplicated once _os_shutdown_notified is set so it fires exactly once
        assert calls == ["WM_QUERYENDSESSION"]

    def test_capture_important_apps_snapshot_redacts_browser_titles_when_enabled(self):
        from src.process_manager import capture_important_apps_snapshot

        p_chrome = MagicMock()
        p_chrome.info = {"pid": 7101, "name": "chrome.exe", "memory_info": MagicMock(rss=250 * 1024 * 1024)}
        p_blender = MagicMock()
        p_blender.info = {"pid": 7102, "name": "blender.exe", "memory_info": MagicMock(rss=900 * 1024 * 1024)}

        def fake_hwnds(pid):
            return [911, 912] if pid == 7101 else ([913] if pid == 7102 else [])

        def fake_title(hwnd):
            return {
                911: "Private Browser Tab - Google Chrome",
                912: "Second Browser Tab - Google Chrome",
                913: "MainProject.blend - Blender",
            }.get(hwnd, "")

        with patch("src.process_manager.psutil.process_iter", return_value=[p_chrome, p_blender]), \
             patch("src.process_manager.get_hwnds_for_pid", side_effect=fake_hwnds), \
             patch("src.process_manager.win32gui.GetWindowText", side_effect=fake_title):
            snap = capture_important_apps_snapshot(redact_browser_titles=True)

        apps_by_name = {a["name"]: a for a in snap["apps"]}
        assert apps_by_name["chrome.exe"]["window_titles"] == []
        assert apps_by_name["chrome.exe"]["window_count"] == 2
        assert apps_by_name["chrome.exe"]["titles_redacted"] is True
        assert apps_by_name["blender.exe"]["window_titles"] == ["MainProject.blend - Blender"]
        assert apps_by_name["blender.exe"]["window_count"] == 1
        assert apps_by_name["blender.exe"]["titles_redacted"] is False

    def test_tray_format_mode_label_and_v1_version_branding(self):
        from src.tray_indicator import format_mode_label, BCO_VERSION

        assert BCO_VERSION == "1.1.1"
        assert "DRY-RUN" in format_mode_label({"dry_run": True, "enable_os_shutdown": False})
        assert "Shutdown OFF" in format_mode_label({"dry_run": False, "enable_os_shutdown": False})
        assert "Full Shutdown Aktif" in format_mode_label({"dry_run": False, "enable_os_shutdown": True})

    def test_tray_wm_powerbroadcast_suspend_and_resume_callbacks_and_tooltip(self, tmp_path):
        from src.tray_indicator import (
            SystemTrayIndicator,
            WM_POWERBROADCAST,
            PBT_APMSUSPEND,
            PBT_APMRESUMEAUTOMATIC,
            PBT_APMRESUMESUSPEND,
            resolve_tray_state_key,
            build_tray_tooltip,
        )

        suspends = []
        resumes = []
        tray = SystemTrayIndicator(
            get_snapshot_fn=lambda: {},
            on_stop_request=lambda: None,
            log_file_path=str(tmp_path / "bco_daemon.log"),
            icon_dir=str(tmp_path / "icons"),
            history_file_path=str(tmp_path / "bco_history.log"),
            on_power_suspend=lambda src: suspends.append(src),
            on_power_resume=lambda src: resumes.append(src),
        )
        assert tray._wnd_proc(1234, WM_POWERBROADCAST, PBT_APMSUSPEND, 0) == 1
        assert tray._wnd_proc(1234, WM_POWERBROADCAST, PBT_APMRESUMEAUTOMATIC, 0) == 1
        assert tray._wnd_proc(1234, WM_POWERBROADCAST, PBT_APMRESUMESUSPEND, 0) == 1
        assert suspends == ["WM_POWERBROADCAST:PBT_APMSUSPEND"]
        assert resumes == [
            "WM_POWERBROADCAST:PBT_APMRESUMEAUTOMATIC",
            "WM_POWERBROADCAST:PBT_APMRESUMESUSPEND",
        ]

        sleep_snap = {"contingency_state": "SLEEP_SUSPENDED", "sentry_connected": True, "dry_run": False}
        assert resolve_tray_state_key(sleep_snap) == "STANDBY"
        assert "Mode Sleep (S3)" in build_tray_tooltip(sleep_snap)

        resume_snap = {"contingency_state": "POST_RESUME_GRACE (1/3)", "sentry_connected": False, "dry_run": False}
        assert resolve_tray_state_key(resume_snap) == "VERIFYING"
        assert "Bangun Sleep..." in build_tray_tooltip(resume_snap)

    def test_wake_display_for_alert_and_release_windows_triple_layer(self):
        import ctypes
        from src.gui_countdown import (
            DISPLAY_WAKE_TIMEOUT_MS,
            ES_CONTINUOUS,
            ES_DISPLAY_REQUIRED,
            ES_SYSTEM_REQUIRED,
            HWND_BROADCAST,
            MOUSEEVENTF_MOVE,
            SC_MONITORPOWER,
            SMTO_ABORTIFHUNG,
            WM_SYSCOMMAND,
            _INPUT,
            release_display_wake,
            wake_display_for_alert,
        )

        # Verify x64 / platform pointer-aligned INPUT size (40 bytes on 64-bit, 28 on 32-bit)
        expected_size = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
        assert ctypes.sizeof(_INPUT) == expected_size

        fake_kernel32 = MagicMock()
        fake_kernel32.SetThreadExecutionState.return_value = ES_CONTINUOUS
        fake_user32 = MagicMock()
        captured_inputs = []

        def fake_send_input(n_inputs, p_inputs, cb_size):
            arr = ctypes.cast(p_inputs, ctypes.POINTER(_INPUT * n_inputs)).contents
            for item in arr:
                captured_inputs.append((item.type, item.union.mi.dx, item.union.mi.dy, item.union.mi.dwFlags))
            return n_inputs

        fake_user32.SendInput.side_effect = fake_send_input
        fake_user32.SendMessageTimeoutW.return_value = 1

        with patch("src.gui_countdown.sys.platform", "win32"), \
             patch("src.gui_countdown.ctypes.windll", create=True) as mock_windll:
            mock_windll.kernel32 = fake_kernel32
            mock_windll.user32 = fake_user32

            wake_res = wake_display_for_alert()
            rel_res = release_display_wake()

        assert wake_res["supported"] is True
        assert wake_res["execution_state_set"] is True
        assert wake_res["send_input_events"] == 2
        assert wake_res["monitor_power_sent"] is True
        assert wake_res["errors"] == []
        assert rel_res is True

        assert fake_kernel32.SetThreadExecutionState.call_args_list[0].args == (
            ES_CONTINUOUS | ES_DISPLAY_REQUIRED | ES_SYSTEM_REQUIRED,
        )
        assert fake_kernel32.SetThreadExecutionState.call_args_list[1].args == (ES_CONTINUOUS,)
        assert captured_inputs == [
            (0, 1, 0, MOUSEEVENTF_MOVE),
            (0, -1, 0, MOUSEEVENTF_MOVE),
        ]
        assert sum(dx for _, dx, _, _ in captured_inputs) == 0

        smt_args = fake_user32.SendMessageTimeoutW.call_args.args
        assert smt_args[0].value == HWND_BROADCAST
        assert smt_args[1].value == WM_SYSCOMMAND
        assert smt_args[2].value == SC_MONITORPOWER
        assert smt_args[3].value == -1
        assert smt_args[4].value == SMTO_ABORTIFHUNG
        assert smt_args[5].value == DISPLAY_WAKE_TIMEOUT_MS

    def test_wake_display_non_windows_and_win32_failure_never_raises(self):
        from src.gui_countdown import release_display_wake, wake_display_for_alert

        with patch("src.gui_countdown.sys.platform", "linux"):
            res = wake_display_for_alert()
            assert res == {
                "supported": False,
                "execution_state_set": False,
                "send_input_events": 0,
                "monitor_power_sent": False,
                "errors": [],
            }
            assert release_display_wake() is False

        fake_kernel32 = MagicMock()
        fake_kernel32.SetThreadExecutionState.side_effect = OSError("kernel32 unavailable")
        fake_user32 = MagicMock()
        fake_user32.SendInput.side_effect = RuntimeError("send_input failed")
        fake_user32.SendMessageTimeoutW.side_effect = TimeoutError("broadcast blocked")

        with patch("src.gui_countdown.sys.platform", "win32"), \
             patch("src.gui_countdown.ctypes.windll", create=True) as mock_windll:
            mock_windll.kernel32 = fake_kernel32
            mock_windll.user32 = fake_user32

            res_err = wake_display_for_alert()
            rel_err = release_display_wake()

        assert res_err["supported"] is True
        assert len(res_err["errors"]) == 3
        assert rel_err is False

    def test_run_countdown_modal_wakes_and_releases_display_even_on_tclerror(self):
        import tkinter as tk
        from src.gui_countdown import run_countdown_modal

        mock_modal = MagicMock()
        mock_modal.run.return_value = "CANCELLED"

        with patch("src.gui_countdown.wake_display_for_alert") as mock_wake, \
             patch("src.gui_countdown.release_display_wake") as mock_release, \
             patch("src.gui_countdown.CountdownModal", return_value=mock_modal):
            res_ok = run_countdown_modal(countdown_seconds=10, wake_display=True)

        assert res_ok == "CANCELLED"
        mock_wake.assert_called_once()
        mock_release.assert_called_once()

        with patch("src.gui_countdown.wake_display_for_alert") as mock_wake, \
             patch("src.gui_countdown.release_display_wake") as mock_release, \
             patch("src.gui_countdown.CountdownModal", side_effect=tk.TclError("no display")):
            res_err = run_countdown_modal(countdown_seconds=10, wake_display=True)

        assert res_err == "EXPIRED"
        mock_wake.assert_called_once()
        mock_release.assert_called_once()

        with patch("src.gui_countdown.wake_display_for_alert") as mock_wake, \
             patch("src.gui_countdown.release_display_wake") as mock_release, \
             patch("src.gui_countdown.CountdownModal", return_value=mock_modal):
            res_no_wake = run_countdown_modal(countdown_seconds=10, wake_display=False)

        assert res_no_wake == "CANCELLED"
        mock_wake.assert_not_called()
        mock_release.assert_not_called()


