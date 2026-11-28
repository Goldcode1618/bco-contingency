"""
Unit tests for ESP32-C3 Unplug Simulation and Tri-Path Network Decision Matrix (test_unplug_simulation.py)
"""

import json
import logging
import os
import socket
import threading
import time
import pytest
from unittest.mock import MagicMock, patch
from src.bco_daemon import (
    CREATE_NO_WINDOW,
    MasterDaemon,
    acquire_single_instance_mutex,
    apply_local_config_overlay,
    configure_file_logging,
    discover_default_gateway,
    evaluate_decision_tree,
    parse_udp_payload,
    release_single_instance_mutex,
)


def _make_isolated_daemon(tmp_path, extra_cfg=None) -> MasterDaemon:
    tmp_path.mkdir(parents=True, exist_ok=True)
    cfg = {
        "dry_run": True,
        "udp_port": 50505,
        "gateway_ip": "192.168.1.1",
        "heartbeat_timeout_ms": 750,
        "startup_grace_seconds": 15,
        "require_heartbeat_to_arm": True,
        "abort_cooldown_seconds": 300,
        "countdown_seconds": 10,
        "backup_dir": str(tmp_path / "backup"),
    }
    if extra_cfg:
        cfg.update(extra_cfg)
    cfg_path = tmp_path / "orchestrator_config.json"
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    return MasterDaemon(config_path=str(cfg_path))


class TestUnplugSimulationAndTriPathMatrix:
    def test_normal_heartbeat_state(self):
        """Under normal operation with 4Hz heartbeats, no trigger should fire."""
        res = evaluate_decision_tree(
            elapsed_heartbeat=0.15,
            gateway_online=True,
            heartbeat_timeout_sec=0.75
        )
        assert res is None

    def test_unplug_esp32_only_at_sub_5s(self):
        """When user unplugs ESP32, but gateway router remains online, Path B must NOT trigger."""
        # Test at 0.8s, 1.5s, 3.0s, 4.9s
        for elapsed in [0.76, 1.0, 2.5, 4.9]:
            res = evaluate_decision_tree(
                elapsed_heartbeat=elapsed,
                gateway_online=True,
                heartbeat_timeout_sec=0.75
            )
            assert res is None, f"Anti-false alarm failed at elapsed={elapsed}s: triggered {res}"

    def test_unplug_esp32_triggers_path_c_at_5s(self):
        """When ESP32 has been unplugged for > 5.0s, Path C staged fallback MUST trigger."""
        res = evaluate_decision_tree(
            elapsed_heartbeat=5.05,
            gateway_online=True,
            heartbeat_timeout_sec=0.75
        )
        assert res is not None
        assert "PATH_C_STAGED_FALLBACK_TIMEOUT" in res

    def test_full_blackout_dual_failure_triggers_path_b_at_750ms(self):
        """During a real power outage (both ESP32 and gateway drop), Path B MUST trigger within 750ms."""
        res = evaluate_decision_tree(
            elapsed_heartbeat=0.76,
            gateway_online=False,
            heartbeat_timeout_sec=0.75
        )
        assert res is not None
        assert "PATH_B_DUAL_LINK_FAILURE" in res

    def test_fast_path_payload_detection(self):
        """Verifies that fast-path MAINS_FAIL JSON payload is cleanly parsed."""
        raw = b'{"node": "BCO_SENTRY_HW", "status": "MAINS_FAIL", "v_sense": 1.450}'
        parsed = parse_udp_payload(raw)
        assert parsed is not None
        assert parsed.get("status") == "MAINS_FAIL"

    def test_discover_default_gateway_format(self):
        """Verifies that default gateway discovery returns a valid IPv4 string."""
        gw = discover_default_gateway(fallback="192.168.1.1")
        assert isinstance(gw, str)
        assert len(gw.split(".")) == 4

    def test_startup_grace_period_and_armed_guard(self, tmp_path):
        """Unarmed daemon stays passive without first heartbeat; unarmed opt-out respects startup_grace_sec."""
        daemon = _make_isolated_daemon(tmp_path)
        daemon.startup_grace_sec = 15.0
        daemon.first_heartbeat_received = False

        # Armed-only default: stays passive even after startup_grace_sec when no ESP32 ever connected
        assert daemon.should_skip_timeout_evaluation(daemon.start_time + 5.0) is True
        assert daemon.should_skip_timeout_evaluation(daemon.start_time + 16.0) is True

        # Legacy/non-armed mode: skips only during startup_grace_sec
        daemon.require_heartbeat_to_arm = False
        assert daemon.should_skip_timeout_evaluation(daemon.start_time + 5.0) is True
        assert daemon.should_skip_timeout_evaluation(daemon.start_time + 16.0) is False

        # Once first heartbeat is received, timeout evaluation is armed
        daemon.require_heartbeat_to_arm = True
        daemon.first_heartbeat_received = True
        assert daemon.should_skip_timeout_evaluation(daemon.start_time + 5.0) is False

    def test_abort_resumes_monitoring_with_cooldown_without_shutdown(self, tmp_path):
        """When user aborts countdown modal, pipeline returns False, sets cooldown, and updates live IPC."""
        daemon = _make_isolated_daemon(tmp_path)
        with patch("src.bco_daemon.run_countdown_modal", return_value="CANCELLED"):
            completed = daemon.trigger_mitigation_pipeline(trigger_reason="TEST_ABORT")
        assert completed is False
        assert daemon.contingency_triggered is False
        assert daemon.first_heartbeat_received is False
        assert daemon.contingency_state == "IDLE / ARMED"
        assert daemon.should_skip_timeout_evaluation(daemon.start_time + 1.0) is True
        snap = json.loads((tmp_path / "backup" / "Logs" / "bco_live_state.json").read_text(encoding="utf-8"))
        assert snap["contingency_state"] == "IDLE / ARMED"
        assert snap["trigger_reason"] == ""
        assert snap["heartbeat_age_sec"] == -1.0

    def test_stop_daemon_from_modal_terminates_cleanly(self, tmp_path):
        """Clicking the modal kill-switch ('STOP_DAEMON') stops the daemon loop cleanly."""
        daemon = _make_isolated_daemon(tmp_path)
        daemon.running = True
        with patch("src.bco_daemon.run_countdown_modal", return_value="STOP_DAEMON"):
            completed = daemon.trigger_mitigation_pipeline(trigger_reason="TEST_KILL_SWITCH")
        assert completed is True
        assert daemon.running is False
        assert daemon.contingency_state == "STOPPED_BY_USER"
        snap = json.loads((tmp_path / "backup" / "Logs" / "bco_live_state.json").read_text(encoding="utf-8"))
        assert snap["contingency_state"] == "STOPPED_BY_USER"

    def test_stop_flag_halts_run_daemon(self, tmp_path):
        """Presence of bco_stop.flag exits run_daemon immediately without triggering mitigation."""
        daemon = _make_isolated_daemon(tmp_path)
        os.makedirs(daemon.log_dir, exist_ok=True)
        with open(daemon.stop_flag_path, "w", encoding="utf-8") as f:
            f.write("STOP")

        with patch("src.bco_daemon.threading.Thread"):
            daemon.run_daemon()

        assert daemon.running is False
        assert daemon.contingency_state == "STOPPED_BY_USER"
        assert not os.path.exists(daemon.pid_file_path)

    def test_subprocess_calls_use_create_no_window_and_single_instance_mutex(self, tmp_path):
        """Verifies CREATE_NO_WINDOW is passed to subprocess calls and OS mutex rejects duplicates."""
        if os.name == "nt":
            assert CREATE_NO_WINDOW != 0

        with patch("src.bco_daemon.subprocess.check_output", return_value="192.168.1.1\n") as mock_co:
            gw = discover_default_gateway()
            assert gw == "192.168.1.1"
            assert mock_co.call_args.kwargs.get("creationflags") == CREATE_NO_WINDOW

        daemon = _make_isolated_daemon(tmp_path)
        daemon.running = True

        def fake_ping(*args, **kwargs):
            daemon.running = False
            res = MagicMock()
            res.returncode = 0
            return res

        with patch("src.bco_daemon.socket.socket") as mock_sock, \
             patch("src.bco_daemon.icmp_ping_native", return_value=None), \
             patch("src.bco_daemon.subprocess.run", side_effect=fake_ping) as mock_run, \
             patch("src.bco_daemon.time.sleep"):
            mock_sock.return_value.connect.side_effect = OSError("refused")
            daemon._gateway_watcher_worker()
            assert mock_run.call_args.kwargs.get("creationflags") == CREATE_NO_WINDOW

        if os.name == "nt":
            m_name = r"Local\BCO_UnitTest_SingleInstance_Mutex"
            h1 = acquire_single_instance_mutex(m_name)
            assert h1 is not None and h1 > 0
            try:
                h2 = acquire_single_instance_mutex(m_name)
                assert h2 is None
            finally:
                release_single_instance_mutex(h1)

    def test_decision_tree_prioritizes_path_b_over_path_c_when_gateway_down(self):
        """Even after 5.0s, dual-link failure (gateway offline) must classify as Path B, not Path C."""
        res = evaluate_decision_tree(
            elapsed_heartbeat=5.5,
            gateway_online=False,
            heartbeat_timeout_sec=0.75,
        )
        assert res is not None
        assert "PATH_B_DUAL_LINK_FAILURE" in res

    def test_discover_default_gateway_parses_route_print_and_is_fast(self):
        """Parses Windows route print output picking lowest-metric active route and completes well under 1s."""
        sample_route_out = """
===========================================================================
IPv4 Route Table
===========================================================================
Active Routes:
Network Destination        Netmask          Gateway       Interface  Metric
          0.0.0.0          0.0.0.0      10.10.10.1     10.10.10.50     50
          0.0.0.0          0.0.0.0     192.168.8.1     192.168.8.2     25
===========================================================================
Persistent Routes:
          0.0.0.0          0.0.0.0      172.16.0.1  Default
===========================================================================
"""
        with patch("src.bco_daemon.subprocess.check_output", return_value=sample_route_out):
            assert discover_default_gateway(fallback="192.168.1.1") == "192.168.8.1"

        t0 = time.perf_counter()
        gw = discover_default_gateway(fallback="192.168.1.1")
        elapsed = time.perf_counter() - t0
        assert len(gw.split(".")) == 4
        assert elapsed < 1.0

    def test_stop_daemon_writes_stop_flag_and_vbs_respects_it(self, tmp_path):
        """STOP_DAEMON writes bco_stop.flag, and run_bco_silent.vbs respects stop flag unless --force is passed."""
        daemon = _make_isolated_daemon(tmp_path)
        daemon.running = True
        with patch("src.bco_daemon.run_countdown_modal", return_value="STOP_DAEMON"):
            completed = daemon.trigger_mitigation_pipeline(trigger_reason="FAST_PATH_MAINS_FAIL_PACKET")
        assert completed is True
        assert daemon.running is False
        assert os.path.exists(daemon.stop_flag_path)

        vbs_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "scripts", "run_bco_silent.vbs")
        with open(vbs_path, "r", encoding="utf-8") as f:
            vbs_text = f.read()
        assert "WScript.Quit 0" in vbs_text
        assert "forceStart" in vbs_text

    def test_path_a_runs_on_main_thread_respects_cooldown_and_exits_on_completion(self, tmp_path):
        """
        Path A UDP MAINS_FAIL must dispatch to run_daemon() on the main thread,
        suppress re-triggers during abort cooldown, and exit run_daemon() cleanly on completion.
        """
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.bind(("127.0.0.1", 0))
        free_port = probe.getsockname()[1]
        probe.close()

        daemon = _make_isolated_daemon(tmp_path, extra_cfg={
            "udp_port": free_port,
            "abort_cooldown_seconds": 300,
            "auto_scan_on_startup": False,
            "fast_path_verify_seconds": 0.05,
            "dry_run": True,
        })

        modal_threads = []
        modal_results = iter(["CANCELLED", "EXPIRED"])

        def fake_modal(**kwargs):
            modal_threads.append(threading.current_thread() is threading.main_thread())
            return next(modal_results)

        def send_mains_fail_burst():
            sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                msg = b'{"node":"BCO_SENTRY_HW","status":"MAINS_FAIL","grid_state":0,"v_sense":0.5}'
                for _ in range(3):
                    sender.sendto(msg, ("127.0.0.1", free_port))
            finally:
                sender.close()

        def driver():
            try:
                deadline = time.perf_counter() + 3.0
                while (not daemon.running) and time.perf_counter() < deadline:
                    time.sleep(0.02)
                time.sleep(0.15)
                # 1. First burst -> should trigger modal (CANCELLED -> enters 300s cooldown)
                send_mains_fail_burst()
                deadline = time.perf_counter() + 3.0
                while len(modal_threads) < 1 and time.perf_counter() < deadline:
                    time.sleep(0.02)
                assert len(modal_threads) >= 1
                # Wait for cooldown to be recorded
                time.sleep(0.15)
                # 2. Second burst during cooldown -> MUST NOT trigger modal
                send_mains_fail_burst()
                time.sleep(0.2)
                assert len(modal_threads) == 1
                # 3. Expire cooldown and send third burst -> should trigger modal (EXPIRED -> daemon exits)
                daemon.abort_cooldown_until = 0.0
                send_mains_fail_burst()
            except Exception:
                daemon.running = False
                daemon._wakeup_event.set()
                raise

        t_driver = threading.Thread(target=driver, daemon=True)
        with patch("src.bco_daemon._gateway_watcher_worker", create=True), \
             patch.object(daemon, "_gateway_watcher_worker", side_effect=lambda: None), \
             patch("src.bco_daemon.run_countdown_modal", side_effect=fake_modal), \
             patch("src.bco_daemon.capture_important_apps_snapshot", return_value={"total_monitored_apps": 0, "active_render_workloads": [], "apps": []}), \
             patch("src.bco_daemon.execute_office_rescue", return_value={"status": "COMPLETED", "total_documents_saved": 0, "total_errors": 0}), \
             patch("src.bco_daemon.mitigate_processes", return_value={"status": "COMPLETED", "mitigated_count": 0}):
            t_driver.start()
            daemon.run_daemon()
            t_driver.join(timeout=2.0)

        assert modal_threads == [True, True]
        assert daemon.running is False
        assert daemon.contingency_state == "DRY_RUN_COMPLETED"
        assert not os.path.exists(daemon.pid_file_path)

        # Direct pipeline call during cooldown must also be suppressed unless respect_cooldown=False
        daemon.abort_cooldown_until = time.perf_counter() + 60.0
        daemon.contingency_triggered = False
        with patch("src.bco_daemon.run_countdown_modal", return_value="EXPIRED") as mock_m:
            assert daemon.trigger_mitigation_pipeline("FAST_PATH_MAINS_FAIL_PACKET") is False
            mock_m.assert_not_called()

    def test_persistent_file_logging_captures_headless_logs(self, tmp_path, monkeypatch):
        """File logging persists BCO.* logs to bco_daemon.log even when sys.stderr is None (pythonw.exe)."""
        monkeypatch.setattr("sys.stderr", None)
        daemon = _make_isolated_daemon(tmp_path)
        log_file = os.path.join(daemon.log_dir, "bco_daemon.log")
        assert os.path.exists(log_file)

        # Calling configure_file_logging again for the same dir must not duplicate managed handlers
        configure_file_logging(daemon.log_dir)
        bco_root = logging.getLogger("BCO")
        managed = [h for h in bco_root.handlers if getattr(h, "_bco_managed_file_handler", False)]
        assert len(managed) == 1

        test_logger = logging.getLogger("BCO.Daemon")
        test_logger.info("HEADLESS_PYTHONW_LOG_MARKER_12345")
        for h in managed:
            h.flush()

        content = open(log_file, "r", encoding="utf-8").read()
        assert "HEADLESS_PYTHONW_LOG_MARKER_12345" in content

        # Clean up managed file handler so pytest tmp_path handles are closed
        for h in list(bco_root.handlers):
            if getattr(h, "_bco_managed_file_handler", False):
                bco_root.removeHandler(h)
                h.close()

    def test_discover_default_gateway_ignores_persistent_routes_when_no_active_routes(self):
        """When Active Routes is None, Persistent Routes must not be mistaken for an active gateway."""
        sample_no_active = """
===========================================================================
Active Routes:
  None
===========================================================================
Persistent Routes:
  Network Address          Netmask  Gateway Address  Metric
          0.0.0.0          0.0.0.0      172.16.0.1     10.0.0.2     1
===========================================================================
"""
        with patch("src.bco_daemon.subprocess.check_output", return_value=sample_no_active):
            assert discover_default_gateway(fallback="192.168.1.1") == "192.168.1.1"

    def test_write_live_state_is_thread_safe(self, tmp_path):
        """Concurrent _write_live_state calls across threads must not raise or corrupt JSON."""
        daemon = _make_isolated_daemon(tmp_path)
        errors = []

        def writer(idx: int):
            try:
                for step in range(25):
                    daemon._write_live_state(
                        sentry_ip="127.0.0.1",
                        payload={"seq": idx * 100 + step, "v_sense": 3.21, "grid_state": 1, "rssi": -42},
                    )
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=writer, args=(i,)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5.0)

        assert errors == []
        with open(daemon.live_state_path, "r", encoding="utf-8") as f:
            snap = json.load(f)
        assert snap["sentry_ip"] == "127.0.0.1"

        bco_root = logging.getLogger("BCO")
        for h in list(bco_root.handlers):
            if getattr(h, "_bco_managed_file_handler", False):
                bco_root.removeHandler(h)
                h.close()

    def test_vbs_and_stop_ps1_match_versioned_store_python_executables(self):
        """run_bco_silent.vbs and scripts/stop_bco.ps1 must match pythonw3.12.exe / python3.12.exe."""
        import re
        root = os.path.dirname(os.path.dirname(__file__))
        vbs_text = open(os.path.join(root, "scripts", "run_bco_silent.vbs"), "r", encoding="utf-8").read()
        assert "LIKE 'pythonw%.exe'" in vbs_text
        assert "LIKE 'python%.exe'" in vbs_text

        ps1_text = open(os.path.join(root, "scripts", "stop_bco.ps1"), "r", encoding="utf-8").read()
        match = re.search(r"-match '([^']+)'", ps1_text)
        assert match is not None
        pattern = match.group(1)
        for exe in ("python.exe", "pythonw.exe", "python3.12.exe", "pythonw3.12.exe", "wscript.exe"):
            assert re.match(pattern, exe, re.IGNORECASE), f"{exe} failed to match {pattern}"
        assert not re.match(pattern, "mypython.exe", re.IGNORECASE)


class TestRancangan1VerificationMatrix:
    def test_scenario_1_normal_healthy_heartbeat_no_trigger(self, tmp_path):
        """Scenario 1 (Normal): 4Hz heartbeats + gateway UP must not trigger mitigation."""
        daemon = _make_isolated_daemon(tmp_path)
        daemon.first_heartbeat_received = True
        daemon.last_heartbeat_time = time.perf_counter()
        daemon.gateway_online = True
        reason = evaluate_decision_tree(
            elapsed_heartbeat=0.25,
            gateway_online=True,
            heartbeat_timeout_sec=daemon.heartbeat_timeout_sec,
        )
        assert reason is None
        assert daemon.contingency_state == "WAITING_FOR_SENTRY" or not daemon.contingency_triggered

    def test_scenario_2_true_blackout_path_b_without_beacon_triggers_mitigation(self, tmp_path):
        """
        Scenario 2 (True Blackout Path B): Heartbeat lost > 0.75s, Gateway fails all probes,
        and SoftAP beacon BCO_MAINS_OK_NO_ROUTER is NOT detected -> VERIFIED_PATH_B_DUAL_LINK_FAILURE.
        """
        daemon = _make_isolated_daemon(tmp_path, extra_cfg={"disconnect_verify_seconds": 0.4})
        daemon.running = True
        daemon.first_heartbeat_received = True
        daemon.last_heartbeat_time = time.perf_counter() - 1.0

        with patch.object(daemon, "_probe_gateway_active", return_value=False), \
             patch.object(daemon, "_probe_host_icmp", return_value=False), \
             patch.object(daemon, "_scan_wifi_ssids", return_value=(["Dea", "NeighborWiFi"], None)) as mock_scan:
            confirmed, reason = daemon.verify_before_trigger("PATH_B_DUAL_LINK_FAILURE")

        assert confirmed is True
        assert reason.startswith("VERIFIED_PATH_B_DUAL_LINK_FAILURE")
        mock_scan.assert_called()
        assert daemon.last_verification_summary["outcome"] == "DUAL_LINK_CONFIRMED"

        with patch("src.bco_daemon.run_countdown_modal", return_value="EXPIRED"), \
             patch("src.bco_daemon.execute_office_rescue", return_value={"status": "COMPLETED", "total_documents_saved": 0, "total_errors": 0}), \
             patch("src.bco_daemon.mitigate_processes", return_value={"status": "COMPLETED", "mitigated_count": 0}):
            completed = daemon.trigger_mitigation_pipeline(trigger_reason=reason)
        assert completed is True
        assert daemon.contingency_state == "DRY_RUN_COMPLETED"

    def test_scenario_3_pc_mains_fail_router_online_path_a_and_path_c(self, tmp_path):
        """
        Scenario 3 (PC Mains Fail while Router stays ON):
        Both Path A (MAINS_FAIL fast-path) and Path C (allow_path_c_trigger + ESP32 ICMP dead + GW online)
        must confirm trigger and execute mitigation.
        """
        daemon_a = _make_isolated_daemon(tmp_path / "a", extra_cfg={"fast_path_verify_seconds": 0.05})
        daemon_a.running = True
        with patch.object(daemon_a, "_probe_gateway_active", return_value=True):
            confirmed_a, reason_a = daemon_a.verify_before_trigger("FAST_PATH_MAINS_FAIL_PACKET")
        assert confirmed_a is True
        assert reason_a == "VERIFIED_FAST_PATH_MAINS_FAIL_PACKET"
        assert daemon_a.last_verification_summary["gateway_online"] is True

        daemon_c = _make_isolated_daemon(
            tmp_path / "c",
            extra_cfg={"disconnect_verify_seconds": 0.3, "allow_path_c_trigger": True},
        )
        daemon_c.running = True
        daemon_c.first_heartbeat_received = True
        daemon_c.last_telemetry = {"sentry_ip": "192.168.1.7"}
        with patch.object(daemon_c, "_probe_gateway_active", return_value=True), \
             patch.object(daemon_c, "_probe_host_icmp", return_value=False):
            confirmed_c, reason_c = daemon_c.verify_before_trigger("PATH_C_STAGED_FALLBACK_TIMEOUT")
        assert confirmed_c is True
        assert reason_c.startswith("VERIFIED_PATH_C_SENTRY_DISCONNECTED")
        assert daemon_c.last_verification_summary["outcome"] == "PATH_C_CONFIRMED"

    def test_scenario_4_router_down_mains_ok_cancels_shutdown_and_enters_15s_backoff(self, tmp_path):
        """
        Scenario 4 (Router Mati + Listrik Nyala):
        Gateway fails all probes, but ESP32 SoftAP beacon 'BCO_MAINS_OK_NO_ROUTER' is detected ->
        ROUTER_DOWN_MAINS_OK, cancel shutdown, enter 15s backoff, update state & tray.
        """
        daemon = _make_isolated_daemon(tmp_path, extra_cfg={"disconnect_verify_seconds": 0.4})
        daemon.running = True
        daemon.first_heartbeat_received = True
        daemon._tray = MagicMock()

        t_before = time.perf_counter()
        with patch.object(daemon, "_probe_gateway_active", return_value=False), \
             patch.object(daemon, "_probe_host_icmp", return_value=False), \
             patch.object(daemon, "_scan_wifi_ssids", return_value=(["BCO_MAINS_OK_NO_ROUTER"], None)):
            confirmed, reason = daemon.verify_before_trigger("PATH_B_DUAL_LINK_FAILURE")

        assert confirmed is False
        assert reason == "ROUTER_DOWN_MAINS_OK"
        assert daemon.contingency_state == "ROUTER_DOWN (MAINS_OK)"
        assert daemon.verify_backoff_until >= t_before + 14.0
        assert daemon.should_skip_timeout_evaluation(time.perf_counter()) is True
        daemon._tray.notify.assert_called_once()
        snap = json.loads((tmp_path / "backup" / "Logs" / "bco_live_state.json").read_text(encoding="utf-8"))
        assert snap["contingency_state"] == "ROUTER_DOWN (MAINS_OK)"
        assert snap["last_verification"]["outcome"] == "ROUTER_DOWN_MAINS_OK"

    def test_discover_default_gateway_excludes_virtual_adapters(self):
        """discover_default_gateway must prefer physical Wi-Fi/LAN adapter over lower-metric virtual adapters."""
        sample_multi_route = """
===========================================================================
IPv4 Route Table
===========================================================================
Active Routes:
Network Destination        Netmask          Gateway       Interface  Metric
          0.0.0.0          0.0.0.0    192.168.210.2    192.168.210.1     10
          0.0.0.0          0.0.0.0      192.168.1.1      192.168.1.6     35
===========================================================================
"""
        with patch("src.bco_daemon.subprocess.check_output", return_value=sample_multi_route), \
             patch("src.bco_daemon._get_virtual_interface_ips", return_value={"192.168.210.1"}):
            assert discover_default_gateway(fallback="192.168.1.1") == "192.168.1.1"

    def test_scan_wifi_ssids_handles_access_denied_gracefully(self, caplog):
        """Error 5 from netsh/wlanapi must log WLAN_SCAN_ACCESS_DENIED without raising."""
        from src.bco_daemon import _scan_wifi_ssids_netsh
        denied_res = MagicMock(returncode=1, stdout="Function WlanQueryInterface returns error 5: Access is denied.", stderr="")
        with caplog.at_level(logging.WARNING, logger="BCO.Daemon"), \
             patch("src.bco_daemon.subprocess.run", return_value=denied_res):
            ssids, err = _scan_wifi_ssids_netsh()
        assert ssids == []
        assert err == "WLAN_SCAN_ACCESS_DENIED"
        assert "WLAN_SCAN_ACCESS_DENIED" in caplog.text


class TestPresencePopupAndProxmoxModes:
    def test_admin_present_yes_manual_skips_office_save_and_endtask(self, tmp_path):
        """Admin clicking 'Ya, Saya di Sini (Manual)' (CANCELLED) must NOT call Office rescue or process endtask."""
        daemon = _make_isolated_daemon(tmp_path)
        with patch("src.bco_daemon.run_countdown_modal", return_value="CANCELLED") as mock_modal, \
             patch("src.bco_daemon.execute_office_rescue") as mock_office, \
             patch("src.bco_daemon.mitigate_processes") as mock_proc:
            completed = daemon.trigger_mitigation_pipeline(trigger_reason="VERIFIED_PATH_C_SENTRY_DISCONNECTED")

        assert completed is False
        mock_modal.assert_called_once()
        mock_office.assert_not_called()
        mock_proc.assert_not_called()

    def test_admin_execute_now_no_button_runs_phase_2_to_4_immediately(self, tmp_path):
        """Admin clicking 'Tidak, Jalankan Sekarang' (EXECUTE_NOW) must immediately execute Phase 2-4."""
        daemon = _make_isolated_daemon(tmp_path)
        with patch("src.bco_daemon.run_countdown_modal", return_value="EXECUTE_NOW"), \
             patch("src.bco_daemon.execute_office_rescue", return_value={"status": "COMPLETED", "total_documents_saved": 0, "total_errors": 0}) as mock_office, \
             patch("src.bco_daemon.mitigate_processes", return_value={"status": "COMPLETED", "mitigated_count": 0}) as mock_proc:
            completed = daemon.trigger_mitigation_pipeline(trigger_reason="VERIFIED_PATH_C_SENTRY_DISCONNECTED")

        assert completed is True
        assert daemon.contingency_state == "DRY_RUN_COMPLETED"
        mock_office.assert_called_once()
        mock_proc.assert_called_once()

    def test_no_response_expired_runs_phase_2_to_4_automatically(self, tmp_path):
        """Timeout with no admin response (EXPIRED) must execute Phase 2-4 automatically."""
        daemon = _make_isolated_daemon(tmp_path)
        with patch("src.bco_daemon.run_countdown_modal", return_value="EXPIRED"), \
             patch("src.bco_daemon.execute_office_rescue", return_value={"status": "COMPLETED", "total_documents_saved": 0, "total_errors": 0}) as mock_office, \
             patch("src.bco_daemon.mitigate_processes", return_value={"status": "COMPLETED", "mitigated_count": 0}) as mock_proc:
            completed = daemon.trigger_mitigation_pipeline(trigger_reason="VERIFIED_PATH_C_SENTRY_DISCONNECTED")

        assert completed is True
        assert daemon.contingency_state == "DRY_RUN_COMPLETED"
        mock_office.assert_called_once()
        mock_proc.assert_called_once()

    def test_stop_daemon_from_popup_exits_cleanly_without_phase_2_to_4(self, tmp_path):
        """STOP_DAEMON from modal must write stop flag, stop daemon loop, and NOT execute Phase 2-4."""
        daemon = _make_isolated_daemon(tmp_path)
        daemon.running = True
        with patch("src.bco_daemon.run_countdown_modal", return_value="STOP_DAEMON"), \
             patch("src.bco_daemon.execute_office_rescue") as mock_office, \
             patch("src.bco_daemon.mitigate_processes") as mock_proc:
            completed = daemon.trigger_mitigation_pipeline(trigger_reason="VERIFIED_PATH_C_SENTRY_DISCONNECTED")

        assert completed is True
        assert daemon.running is False
        assert daemon.contingency_state == "STOPPED_BY_USER"
        assert os.path.exists(daemon.stop_flag_path)
        mock_office.assert_not_called()
        mock_proc.assert_not_called()

    def test_gui_tclerror_failsafe_falls_back_to_phase_2_to_4(self, tmp_path, caplog):
        """If GUI modal raises TclError inside daemon, pipeline must fall back to EXPIRED and run Phase 2-4."""
        import tkinter as tk
        daemon = _make_isolated_daemon(tmp_path)
        with caplog.at_level(logging.WARNING, logger="BCO.Daemon"), \
             patch("src.bco_daemon.run_countdown_modal", side_effect=tk.TclError("cannot open display")), \
             patch("src.bco_daemon.execute_office_rescue", return_value={"status": "COMPLETED", "total_documents_saved": 0, "total_errors": 0}) as mock_office, \
             patch("src.bco_daemon.mitigate_processes", return_value={"status": "COMPLETED", "mitigated_count": 0}) as mock_proc:
            completed = daemon.trigger_mitigation_pipeline(trigger_reason="VERIFIED_PATH_C_SENTRY_DISCONNECTED")

        assert completed is True
        assert daemon.contingency_state == "DRY_RUN_COMPLETED"
        assert "Falling back to EXPIRED" in caplog.text
        mock_office.assert_called_once()
        mock_proc.assert_called_once()

    def test_proxmox_headless_auto_bypasses_gui_and_runs_mitigation(self, tmp_path):
        """presence_prompt_mode='headless_auto' skips run_countdown_modal and executes Phase 2-4 directly."""
        daemon = _make_isolated_daemon(tmp_path, extra_cfg={"presence_prompt_mode": "headless_auto"})
        with patch("src.bco_daemon.run_countdown_modal") as mock_modal, \
             patch("src.bco_daemon.execute_office_rescue", return_value={"status": "COMPLETED", "total_documents_saved": 0, "total_errors": 0}) as mock_office, \
             patch("src.bco_daemon.mitigate_processes", return_value={"status": "COMPLETED", "mitigated_count": 0}) as mock_proc:
            completed = daemon.trigger_mitigation_pipeline(trigger_reason="VERIFIED_PATH_C_SENTRY_DISCONNECTED")

        assert completed is True
        assert daemon.contingency_state == "DRY_RUN_COMPLETED"
        mock_modal.assert_not_called()
        mock_office.assert_called_once()
        mock_proc.assert_called_once()

    def test_invalid_presence_config_values_log_warning_and_fallback(self, tmp_path, caplog):
        """Unknown presence_prompt_mode or popup_position must log warnings and fall back safely."""
        with caplog.at_level(logging.WARNING, logger="BCO.Daemon"):
            daemon = _make_isolated_daemon(
                tmp_path,
                extra_cfg={"presence_prompt_mode": "unknown_mode", "popup_position": "top_mars"},
            )
        assert daemon.presence_prompt_mode == "interactive_corner_prompt"
        assert daemon.popup_position == "bottom_right"
        assert "Invalid presence_prompt_mode" in caplog.text
        assert "Invalid popup_position" in caplog.text

    def test_enable_os_shutdown_false_blocks_shutdown_even_when_dry_run_false(self, tmp_path):
        """With dry_run=False and enable_os_shutdown=False, Phase 2 & 3 run (with flush) but OS shutdown MUST NOT run."""
        daemon = _make_isolated_daemon(
            tmp_path,
            extra_cfg={"dry_run": False, "enable_os_shutdown": False, "post_mitigation_flush_seconds": 0.05},
        )
        with patch("src.bco_daemon.run_countdown_modal", return_value="EXPIRED"), \
             patch("src.bco_daemon.execute_office_rescue", return_value={"status": "COMPLETED", "total_documents_saved": 2, "total_errors": 0}) as mock_office, \
             patch("src.bco_daemon.mitigate_processes", return_value={"status": "COMPLETED", "mitigated_count": 5, "mandatory_endtask_count": 4, "escalated_terminated_count": 1, "remaining_endtask_count": 0}) as mock_proc, \
             patch("src.bco_daemon.time.sleep") as mock_sleep, \
             patch("src.bco_daemon.subprocess.run") as mock_subproc:
            completed = daemon.trigger_mitigation_pipeline(trigger_reason="VERIFIED_PATH_C_SENTRY_DISCONNECTED")

        assert completed is True
        assert daemon.contingency_state == "MITIGATION_COMPLETED (SHUTDOWN_DISABLED)"
        mock_office.assert_called_once()
        mock_proc.assert_called_once()
        mock_sleep.assert_called_once_with(0.05)
        mock_subproc.assert_not_called()
        phase4 = daemon.auditor.phase_results["PHASE_4_SHUTDOWN"]
        assert phase4["status"] == "SHUTDOWN_DISABLED"
        assert phase4["pre_shutdown_verify"]["office_saved"] == 2
        assert phase4["pre_shutdown_verify"]["mandatory_endtask_count"] == 4
        assert phase4["pre_shutdown_verify"]["remaining_endtask_count"] == 0


class TestHostAuthorizationAndRecoverySnapshots:
    def test_host_authorization_allows_am5_and_blocks_unauthorized_host(self, tmp_path):
        from src.bco_daemon import verify_host_authorization

        marker = tmp_path / "installed_host.json"
        marker.write_text(
            json.dumps({"installed_hostname": "GOLDENRATIO1618", "authorized_hosts": ["GOLDENRATIO1618"]}),
            encoding="utf-8",
        )
        with patch("src.bco_daemon.socket.gethostname", return_value="GOLDENRATIO1618"):
            ok, msg = verify_host_authorization(["GOLDENRATIO1618"], True, str(marker))
        assert ok is True
        assert "AUTHORIZED_HOST:GOLDENRATIO1618" in msg

        # Foreign PC must be blocked cleanly by run_daemon before starting threads
        daemon = _make_isolated_daemon(
            tmp_path,
            extra_cfg={"allowed_hostnames": ["GOLDENRATIO1618"], "require_install_marker": True},
        )
        with patch("src.bco_daemon.socket.gethostname", return_value="FOREIGN-PC"), \
             patch("src.bco_daemon.threading.Thread") as mock_thread:
            daemon.run_daemon()
        assert daemon.running is False
        assert daemon.contingency_state == "UNAUTHORIZED_HOST"
        mock_thread.assert_not_called()

    def test_host_authorization_accepts_utf8_bom_install_marker(self, tmp_path):
        from src.bco_daemon import verify_host_authorization

        marker = tmp_path / "installed_host.json"
        marker.write_text(
            json.dumps({"installed_hostname": "GOLDENRATIO1618", "authorized_hosts": ["GOLDENRATIO1618"]}),
            encoding="utf-8-sig",
        )
        assert marker.read_bytes().startswith(b"\xef\xbb\xbf")

        with patch("src.bco_daemon.socket.gethostname", return_value="GOLDENRATIO1618"):
            ok, msg = verify_host_authorization(["GOLDENRATIO1618"], True, str(marker))
        assert ok is True
        assert msg == "AUTHORIZED_HOST:GOLDENRATIO1618"

    def test_startup_auto_scan_and_post_boot_recovery_acknowledgement(self, tmp_path, caplog):
        daemon = _make_isolated_daemon(tmp_path)
        daemon._tray = MagicMock()
        os.makedirs(daemon.log_dir, exist_ok=True)
        (tmp_path / "backup" / "Logs" / "bco_last_session_recovery.json").write_text(
            json.dumps({
                "session_id": "BCO_TEST_BLACKOUT",
                "timestamp_wib": "2026-11-28 15:00:00 WIB",
                "saved_documents": [r"C:\Contingency_Backup\Word_Fallback_1.docx"],
                "pre_mitigation_snapshot": {"apps": [{"name": "chrome.exe"}, {"name": "blender.exe"}]},
                "acknowledged": False,
            }),
            encoding="utf-8",
        )
        with caplog.at_level(logging.WARNING, logger="BCO.Daemon"), \
             patch("src.bco_daemon.get_active_physical_ipv4", return_value="192.168.1.6"), \
             patch.object(daemon, "_probe_gateway_active", return_value=True), \
             patch("src.bco_daemon.capture_important_apps_snapshot", return_value={"total_monitored_apps": 1, "active_render_workloads": []}):
            scan = daemon.run_startup_auto_scan()

        assert scan["local_ip"] == "192.168.1.6"
        assert scan["post_boot_recovery_detected"] is True
        assert "[POST-BOOT RECOVERY]" in caplog.text
        daemon._tray.notify.assert_called_once()
        updated_rec = json.loads(open(daemon.recovery_state_path, "r", encoding="utf-8").read())
        assert updated_rec["acknowledged"] is True

    def test_pre_and_post_mitigation_snapshots_recorded_and_recovery_file_written(self, tmp_path):
        daemon = _make_isolated_daemon(tmp_path, extra_cfg={"dry_run": True, "enable_os_shutdown": False})
        fake_pre = {"total_monitored_apps": 2, "active_render_workloads": ["blender.exe"], "apps": [{"name": "chrome.exe"}, {"name": "blender.exe"}]}
        fake_post = {"total_monitored_apps": 1, "active_render_workloads": [], "apps": [{"name": "Antigravity.exe"}]}
        with patch("src.bco_daemon.run_countdown_modal", return_value="EXPIRED"), \
             patch("src.bco_daemon.capture_important_apps_snapshot", side_effect=[fake_pre, fake_post]), \
             patch("src.bco_daemon.execute_office_rescue", return_value={"status": "COMPLETED", "total_documents_saved": 1, "total_errors": 0, "details": {"word": {"saved_documents": ["C:\\Contingency_Backup\\Doc1.docx"]}}}), \
             patch("src.bco_daemon.mitigate_processes", return_value={"status": "COMPLETED", "mitigated_count": 3, "mandatory_endtask_count": 2, "escalated_terminated_count": 0, "remaining_endtask_count": 0}):
            completed = daemon.trigger_mitigation_pipeline(trigger_reason="TEST_RECOVERY_TRACE")

        assert completed is True
        assert os.path.exists(daemon.recovery_state_path)
        rec = json.loads(open(daemon.recovery_state_path, "r", encoding="utf-8").read())
        assert rec["saved_documents"] == ["C:\\Contingency_Backup\\Doc1.docx"]
        assert rec["pre_mitigation_snapshot"]["active_render_workloads"] == ["blender.exe"]
        assert rec["post_mitigation_snapshot"]["total_monitored_apps"] == 1
        assert rec["acknowledged"] is True  # dry_run sessions self-acknowledge
        events = [ev["event"] for ev in daemon.auditor.events]
        assert "IMPORTANT_APPS" in events
        phases = [ev["phase"] for ev in daemon.auditor.events]
        assert "PRE_MITIGATION_SNAPSHOT" in phases
        assert "POST_MITIGATION_SNAPSHOT" in phases

    def test_unified_history_ledger_records_boot_manual_shutdown_and_bco_triggers(self, tmp_path):
        daemon = _make_isolated_daemon(tmp_path, extra_cfg={"dry_run": True, "enable_os_shutdown": False})
        daemon.launch_mode = "AUTO_RUN_STARTUP"

        # 1. Manual start / autorun ledger entry
        daemon._record_history("SYSTEM_BOOT_AUTORUN", "Boot autorun active", {"launch_mode": daemon.launch_mode})
        # 2. Manual Windows OS shutdown capture
        daemon._handle_manual_os_shutdown("WM_QUERYENDSESSION")
        # Duplicate signal should be deduplicated cleanly
        daemon._handle_manual_os_shutdown("WM_ENDSESSION")
        assert daemon.contingency_state == "MANUAL_OS_SHUTDOWN"
        assert daemon.running is False

        # 3. Cancelled BCO trigger
        with patch("src.bco_daemon.run_countdown_modal", return_value="CANCELLED"):
            assert daemon.trigger_mitigation_pipeline(trigger_reason="TEST_CANCEL", respect_cooldown=False) is False

        # 4. Execute-now BCO trigger
        with patch("src.bco_daemon.run_countdown_modal", return_value="EXECUTE_NOW"), \
             patch("src.bco_daemon.capture_important_apps_snapshot", return_value={"total_monitored_apps": 0, "active_render_workloads": [], "apps": []}), \
             patch("src.bco_daemon.execute_office_rescue", return_value={"status": "COMPLETED", "total_documents_saved": 0, "total_errors": 0, "details": {}}), \
             patch("src.bco_daemon.mitigate_processes", return_value={"status": "COMPLETED", "mitigated_count": 0, "mandatory_endtask_count": 0, "escalated_terminated_count": 0, "remaining_endtask_count": 0}):
            assert daemon.trigger_mitigation_pipeline(trigger_reason="TEST_EXECUTE", respect_cooldown=False) is True

        assert os.path.exists(daemon.history_jsonl_path)
        assert os.path.exists(daemon.history_log_path)
        entries = [json.loads(line) for line in open(daemon.history_jsonl_path, "r", encoding="utf-8") if line.strip()]
        event_types = [e["event_type"] for e in entries]
        assert event_types == [
            "SYSTEM_BOOT_AUTORUN",
            "MANUAL_OS_SHUTDOWN_DETECTED",
            "BCO_PROTOCOL_TRIGGERED",
            "BCO_PROTOCOL_TRIGGERED",
        ]
        assert entries[2]["details"]["outcome"] == "CANCELLED"
        assert entries[3]["details"]["outcome"] == "EXECUTE_NOW"
        log_text = open(daemon.history_log_path, "r", encoding="utf-8").read()
        assert "MANUAL_OS_SHUTDOWN_DETECTED" in log_text
        assert "BCO_PROTOCOL_TRIGGERED" in log_text

    def test_scripts_vbs_declares_autorun_flag_under_option_explicit(self):
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        vbs_path = os.path.join(repo_root, "scripts", "run_bco_silent.vbs")
        with open(vbs_path, "r", encoding="utf-8") as f:
            vbs_content = f.read()

        assert "Option Explicit" in vbs_content
        dim_lines = [line for line in vbs_content.splitlines() if line.strip().startswith("Dim ")]
        assert any("autorunFlag" in line for line in dim_lines), "autorunFlag must be declared in Dim for Option Explicit"
        assert "--autorun" in vbs_content

    def test_auto_rearm_three_consecutive_unplug_cycles_in_non_shutdown_mode(self, tmp_path):
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.bind(("127.0.0.1", 0))
        free_port = probe.getsockname()[1]
        probe.close()

        daemon = _make_isolated_daemon(tmp_path, extra_cfg={
            "udp_port": free_port,
            "dry_run": True,
            "enable_os_shutdown": False,
            "auto_rearm_on_non_shutdown": True,
            "stable_recovery_heartbeats_required": 3,
            "fast_path_verify_seconds": 0.05,
        })

        modal_calls = []
        outcomes = iter(["EXPIRED", "EXECUTE_NOW", "EXPIRED"])

        def fake_modal(**kwargs):
            res = next(outcomes)
            modal_calls.append(res)
            return res

        def send_packets(msg: bytes, count: int, delay: float = 0.02):
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                for _ in range(count):
                    sock.sendto(msg, ("127.0.0.1", free_port))
                    time.sleep(delay)
            finally:
                sock.close()

        def wait_for(predicate, timeout: float = 4.0) -> bool:
            deadline = time.perf_counter() + timeout
            while time.perf_counter() < deadline:
                if predicate():
                    return True
                time.sleep(0.02)
            return False

        fail_msg = b'{"node":"BCO_SENTRY_HW","status":"MAINS_FAIL","grid_state":0,"v_sense":0.4}'
        ok_msg = b'{"node":"BCO_SENTRY_HW","status":"HEALTHY","grid_state":1,"v_sense":2.95,"rssi":-48,"seq":10}'

        def driver():
            assert wait_for(lambda: daemon.running)
            time.sleep(0.15)
            # Initial arming + Cycle 1 unplug
            send_packets(ok_msg, 1)
            assert wait_for(lambda: daemon.first_heartbeat_received)
            send_packets(fail_msg, 2)
            assert wait_for(lambda: len(modal_calls) == 1 and daemon._awaiting_rearm)

            # Trailing MAINS_FAIL must stay suppressed while awaiting ESP32 re-arm
            send_packets(fail_msg, 2)
            time.sleep(0.12)
            assert len(modal_calls) == 1

            # Replug -> 3 healthy heartbeats re-arm -> Cycle 2 unplug
            send_packets(ok_msg, 3)
            assert wait_for(lambda: not daemon._awaiting_rearm and daemon.first_heartbeat_received)
            send_packets(fail_msg, 2)
            assert wait_for(lambda: len(modal_calls) == 2 and daemon._awaiting_rearm)

            # Replug again -> 3 healthy heartbeats re-arm -> Cycle 3 unplug
            send_packets(ok_msg, 3)
            assert wait_for(lambda: not daemon._awaiting_rearm and daemon.first_heartbeat_received)
            send_packets(fail_msg, 2)
            assert wait_for(lambda: len(modal_calls) == 3 and daemon._awaiting_rearm)

            daemon.request_clean_stop("TEST_DONE")

        t_driver = threading.Thread(target=driver, daemon=True)
        with patch.object(daemon, "_gateway_watcher_worker", side_effect=lambda: None), \
             patch("src.bco_daemon.run_countdown_modal", side_effect=fake_modal), \
             patch("src.bco_daemon.capture_important_apps_snapshot", return_value={"total_monitored_apps": 0, "active_render_workloads": [], "apps": []}), \
             patch("src.bco_daemon.execute_office_rescue", return_value={"status": "COMPLETED", "total_documents_saved": 0, "total_errors": 0, "details": {}}), \
             patch("src.bco_daemon.mitigate_processes", return_value={"status": "COMPLETED", "mitigated_count": 0, "mandatory_endtask_count": 0, "escalated_terminated_count": 0, "remaining_endtask_count": 0}):
            t_driver.start()
            daemon.run_daemon()
            t_driver.join(timeout=3.0)

        assert modal_calls == ["EXPIRED", "EXECUTE_NOW", "EXPIRED"]
        assert daemon.running is False
        entries = [json.loads(line) for line in open(daemon.history_jsonl_path, "r", encoding="utf-8") if line.strip()]
        triggered = [e for e in entries if e["event_type"] == "BCO_PROTOCOL_TRIGGERED"]
        rearmed = [e for e in entries if e["event_type"] == "SENTRY_REARMED"]
        assert len(triggered) == 3
        assert len(rearmed) == 2
        assert all(e["details"]["reason"] == "AUTO_REARM_AFTER_NON_SHUTDOWN" for e in rearmed)

    def test_cancelled_cooldown_auto_resets_when_esp32_heartbeats_stabilize(self, tmp_path):
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.bind(("127.0.0.1", 0))
        free_port = probe.getsockname()[1]
        probe.close()

        daemon = _make_isolated_daemon(tmp_path, extra_cfg={
            "udp_port": free_port,
            "dry_run": True,
            "enable_os_shutdown": False,
            "abort_cooldown_seconds": 300,
            "auto_reset_cooldown_on_stable_heartbeat": True,
            "stable_recovery_heartbeats_required": 3,
            "auto_rearm_on_non_shutdown": False,
            "fast_path_verify_seconds": 0.05,
        })

        modal_calls = []
        outcomes = iter(["CANCELLED", "EXPIRED"])

        def fake_modal(**kwargs):
            res = next(outcomes)
            modal_calls.append(res)
            return res

        def send_packets(msg: bytes, count: int, delay: float = 0.02):
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                for _ in range(count):
                    sock.sendto(msg, ("127.0.0.1", free_port))
                    time.sleep(delay)
            finally:
                sock.close()

        def wait_for(predicate, timeout: float = 4.0) -> bool:
            deadline = time.perf_counter() + timeout
            while time.perf_counter() < deadline:
                if predicate():
                    return True
                time.sleep(0.02)
            return False

        fail_msg = b'{"node":"BCO_SENTRY_HW","status":"MAINS_FAIL","grid_state":0,"v_sense":0.4}'
        ok_msg = b'{"node":"BCO_SENTRY_HW","status":"HEALTHY","grid_state":1,"v_sense":2.95,"rssi":-48,"seq":20}'

        def driver():
            assert wait_for(lambda: daemon.running)
            time.sleep(0.15)
            # 1. Unplug -> admin clicks CANCELLED -> enters 300s cooldown
            send_packets(fail_msg, 2)
            assert wait_for(lambda: len(modal_calls) == 1 and time.perf_counter() < daemon.abort_cooldown_until)

            # 2. Immediate MAINS_FAIL burst during cooldown must stay suppressed
            send_packets(fail_msg, 2)
            time.sleep(0.15)
            assert len(modal_calls) == 1

            # 3. 3 stable healthy heartbeats clear cooldown -> SENTRY_REARMED
            send_packets(ok_msg, 3)
            assert wait_for(lambda: daemon.abort_cooldown_until == 0.0 and daemon.first_heartbeat_received)

            # 4. Subsequent unplug immediately triggers EXPIRED and exits
            send_packets(fail_msg, 2)

        t_driver = threading.Thread(target=driver, daemon=True)
        with patch.object(daemon, "_gateway_watcher_worker", side_effect=lambda: None), \
             patch("src.bco_daemon.run_countdown_modal", side_effect=fake_modal), \
             patch("src.bco_daemon.capture_important_apps_snapshot", return_value={"total_monitored_apps": 0, "active_render_workloads": [], "apps": []}), \
             patch("src.bco_daemon.execute_office_rescue", return_value={"status": "COMPLETED", "total_documents_saved": 0, "total_errors": 0, "details": {}}), \
             patch("src.bco_daemon.mitigate_processes", return_value={"status": "COMPLETED", "mitigated_count": 0, "mandatory_endtask_count": 0, "escalated_terminated_count": 0, "remaining_endtask_count": 0}):
            t_driver.start()
            daemon.run_daemon()
            t_driver.join(timeout=3.0)

        assert modal_calls == ["CANCELLED", "EXPIRED"]
        entries = [json.loads(line) for line in open(daemon.history_jsonl_path, "r", encoding="utf-8") if line.strip()]
        rearmed = [e for e in entries if e["event_type"] == "SENTRY_REARMED"]
        assert len(rearmed) == 1
        assert rearmed[0]["details"]["reason"] == "COOLDOWN_CLEARED_ON_STABLE_RECOVERY"


class TestBrowserCloseModeConfigWiring:
    def test_daemon_browser_close_mode_defaults_fallback_and_passes_to_mitigate(self, tmp_path, caplog):
        daemon_default = _make_isolated_daemon(tmp_path)
        assert daemon_default.browser_close_mode == "terminate"

        with caplog.at_level(logging.WARNING, logger="BCO.Daemon"):
            daemon_invalid = _make_isolated_daemon(
                tmp_path,
                extra_cfg={"browser_close_mode": "invalid_browser_mode"},
            )
        assert daemon_invalid.browser_close_mode == "terminate"
        assert "Invalid browser_close_mode" in caplog.text

        with patch("src.bco_daemon.run_countdown_modal", return_value="EXPIRED"), \
             patch("src.bco_daemon.execute_office_rescue", return_value={"status": "COMPLETED", "total_documents_saved": 0, "total_errors": 0}), \
             patch("src.bco_daemon.mitigate_processes", return_value={"status": "COMPLETED", "mitigated_count": 0}) as mock_proc:
            completed = daemon_default.trigger_mitigation_pipeline(trigger_reason="VERIFIED_PATH_C_SENTRY_DISCONNECTED")

        assert completed is True
        mock_proc.assert_called_once()
        assert mock_proc.call_args.kwargs.get("browser_close_mode") == "terminate"
        assert mock_proc.call_args.kwargs.get("browser_grace_sec") == daemon_default.browser_grace_sec
        assert mock_proc.call_args.kwargs.get("render_grace_sec") == daemon_default.render_grace_sec

    def test_manual_os_shutdown_ignored_when_bco_executing_shutdown(self, tmp_path):
        daemon = _make_isolated_daemon(
            tmp_path,
            extra_cfg={"dry_run": False, "enable_os_shutdown": True},
        )
        daemon.contingency_state = "SHUTDOWN_EXECUTING"
        daemon.running = True

        daemon._handle_manual_os_shutdown("WM_QUERYENDSESSION")

        assert daemon.contingency_state == "SHUTDOWN_EXECUTING"
        assert daemon._manual_os_shutdown_recorded is False
        assert daemon.running is False
        if os.path.exists(daemon.history_jsonl_path):
            entries = [
                json.loads(line)
                for line in open(daemon.history_jsonl_path, "r", encoding="utf-8")
                if line.strip()
            ]
            assert not any(e["event_type"] == "MANUAL_OS_SHUTDOWN_DETECTED" for e in entries)


class TestCountdownFlickerRecoveryAndAutostart:
    def test_countdown_auto_cancels_after_required_healthy_heartbeats_and_retriggers_on_second_outage(self, tmp_path):
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.bind(("127.0.0.1", 0))
        free_port = probe.getsockname()[1]
        probe.close()

        daemon = _make_isolated_daemon(tmp_path, extra_cfg={
            "udp_port": free_port,
            "dry_run": True,
            "enable_os_shutdown": False,
            "auto_cancel_countdown_on_recovery": True,
            "countdown_recovery_heartbeats_required": 3,
            "auto_rearm_on_non_shutdown": False,
            "fast_path_verify_seconds": 0.05,
        })

        modal_results = []
        modal_1_opened = threading.Event()
        modal_1_closed = threading.Event()
        call_counter = {"n": 0}

        def fake_modal(**kwargs):
            call_counter["n"] += 1
            idx = call_counter["n"]
            rec_fn = kwargs.get("recovery_check_fn")
            if idx == 1:
                modal_1_opened.set()
                deadline = time.perf_counter() + 3.0
                while time.perf_counter() < deadline:
                    if rec_fn and rec_fn():
                        modal_results.append("AUTO_CANCELLED_RECOVERED")
                        modal_1_closed.set()
                        return "AUTO_CANCELLED_RECOVERED"
                    time.sleep(0.01)
                modal_results.append("EXPIRED")
                modal_1_closed.set()
                return "EXPIRED"
            modal_results.append("EXPIRED")
            return "EXPIRED"

        def send_packets(msg: bytes, count: int, delay: float = 0.02):
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                for _ in range(count):
                    sock.sendto(msg, ("127.0.0.1", free_port))
                    time.sleep(delay)
            finally:
                sock.close()

        def wait_for(predicate, timeout: float = 4.0) -> bool:
            deadline = time.perf_counter() + timeout
            while time.perf_counter() < deadline:
                if predicate():
                    return True
                time.sleep(0.02)
            return False

        fail_msg = b'{"node":"BCO_SENTRY_HW","status":"MAINS_FAIL","grid_state":0,"v_sense":0.4}'
        ok_msg = b'{"node":"BCO_SENTRY_HW","status":"HEALTHY","grid_state":1,"v_sense":2.95,"rssi":-48,"seq":30}'

        def driver():
            assert wait_for(lambda: daemon.running)
            time.sleep(0.15)
            # 1. First outage opens countdown modal #1
            send_packets(fail_msg, 2)
            assert modal_1_opened.wait(timeout=3.0)
            assert daemon._in_countdown is True

            # 2. Only 2 HEALTHY packets (< 3 required) must NOT cancel countdown yet
            send_packets(ok_msg, 2)
            time.sleep(0.12)
            assert not modal_1_closed.is_set()
            assert daemon._countdown_recovery_streak == 2

            # 3. Brief PLN flicker (MAINS_FAIL) resets countdown recovery streak to 0
            send_packets(fail_msg, 1)
            assert wait_for(lambda: daemon._countdown_recovery_streak == 0)
            assert not modal_1_closed.is_set()

            # 4. 3 consecutive HEALTHY packets auto-cancel countdown and disarm cooldown
            send_packets(ok_msg, 3)
            assert modal_1_closed.wait(timeout=3.0)
            assert wait_for(
                lambda: (not daemon.contingency_triggered)
                and daemon.contingency_state == "IDLE / ARMED"
                and daemon.abort_cooldown_until == 0.0
            )
            time.sleep(0.08)

            # 5. Second outage right after recovery re-triggers immediately without cooldown
            send_packets(fail_msg, 2)

        t_driver = threading.Thread(target=driver, daemon=True)
        with patch.object(daemon, "_gateway_watcher_worker", side_effect=lambda: None), \
             patch("src.bco_daemon.run_countdown_modal", side_effect=fake_modal), \
             patch("src.bco_daemon.capture_important_apps_snapshot", return_value={"total_monitored_apps": 0, "active_render_workloads": [], "apps": []}), \
             patch("src.bco_daemon.execute_office_rescue", return_value={"status": "COMPLETED", "total_documents_saved": 0, "total_errors": 0, "details": {}}), \
             patch("src.bco_daemon.mitigate_processes", return_value={"status": "COMPLETED", "mitigated_count": 0, "mandatory_endtask_count": 0, "escalated_terminated_count": 0, "remaining_endtask_count": 0}):
            t_driver.start()
            daemon.run_daemon()
            t_driver.join(timeout=3.0)

        assert modal_results == ["AUTO_CANCELLED_RECOVERED", "EXPIRED"]
        entries = [json.loads(line) for line in open(daemon.history_jsonl_path, "r", encoding="utf-8") if line.strip()]
        triggered = [e for e in entries if e["event_type"] == "BCO_PROTOCOL_TRIGGERED"]
        assert len(triggered) == 2
        assert triggered[0]["details"]["outcome"] == "AUTO_CANCELLED_RECOVERED"
        assert triggered[0]["details"]["required_heartbeats"] == 3
        assert triggered[1]["details"]["outcome"] == "EXPIRED"

    def test_install_and_stop_scripts_manage_hkcu_run_autostart(self):
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        install_ps1 = open(
            os.path.join(repo_root, "scripts", "install_autostart_and_firewall.ps1"),
            "r",
            encoding="utf-8-sig",
        ).read()
        stop_ps1 = open(
            os.path.join(repo_root, "scripts", "stop_bco.ps1"),
            "r",
            encoding="utf-8-sig",
        ).read()

        for content in (install_ps1, stop_ps1):
            assert r"Software\Microsoft\Windows\CurrentVersion\Run" in content
            assert "BCO_Contingency_Daemon" in content
        assert "--autorun" in install_ps1

    def test_bco_v1_metadata_files_and_root_vbs_forwarder(self):
        from src.version import BCO_VERSION

        assert BCO_VERSION == "1.1.1"
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        ver_json = json.load(open(os.path.join(repo_root, "BCO_VERSION.json"), "r", encoding="utf-8-sig"))
        assert ver_json["version"] == "1.1.1"
        assert ver_json["status"] == "PRODUCTION_READY"

        for doc_name in ("README.md", "CHANGELOG.md", "CITATION.cff", ".zenodo.json"):
            content = open(os.path.join(repo_root, doc_name), "r", encoding="utf-8-sig").read()
            assert "1.1.1" in content, f"{doc_name} missing 1.1.1"

        root_vbs = open(os.path.join(repo_root, "run_bco_silent.vbs"), "r", encoding="utf-8-sig").read()
        assert "Option Explicit" in root_vbs
        assert r"\scripts\run_bco_silent.vbs" in root_vbs

    def test_audit_logger_version_rotation_and_history_summary_cli(self, tmp_path):
        import subprocess
        import sys
        from src.audit_logger import (
            AuditLogger,
            append_history_event,
            rotate_log_if_needed,
            summarize_history,
        )

        log_dir = tmp_path / "Logs"
        append_history_event(str(log_dir), "SYSTEM_BOOT_AUTORUN", "Boot OK", {"launch_mode": "AUTO_RUN_STARTUP"})
        append_history_event(
            str(log_dir),
            "BCO_PROTOCOL_TRIGGERED",
            "Outage triggered -> AUTO_CANCELLED_RECOVERED",
            {"outcome": "AUTO_CANCELLED_RECOVERED", "office_saved": 2, "apps_mitigated": 5},
        )
        append_history_event(
            str(log_dir),
            "BCO_PROTOCOL_TRIGGERED",
            "Outage triggered -> EXPIRED (EXECUTING_SHUTDOWN)",
            {"outcome": "EXPIRED", "phase4_status": "EXECUTING_SHUTDOWN", "office_saved": 1, "apps_mitigated": 12},
        )

        jsonl_entries = [json.loads(ln) for ln in open(log_dir / "bco_history.jsonl", "r", encoding="utf-8") if ln.strip()]
        assert len(jsonl_entries) == 3
        assert all(e["bco_version"] == "1.1.1" for e in jsonl_entries)

        history_text = (log_dir / "bco_history.log").read_text(encoding="utf-8")
        assert "[v1.1.1]" in history_text

        auditor = AuditLogger(log_dir=str(log_dir), dry_run=False)
        auditor.record_event("PHASE_1_GUI", "TEST_EVENT", {"ok": True})
        report_path = auditor.save_report()
        audit_data = json.load(open(report_path, "r", encoding="utf-8-sig"))
        assert audit_data["bco_version"] == "1.1.1"

        # Test size-based rotation into archive/
        oversized = log_dir / "oversized_sample.log"
        oversized.write_text("X" * 256, encoding="utf-8")
        archived = rotate_log_if_needed(str(oversized), max_bytes=128)
        assert archived is not None and os.path.exists(archived)
        assert os.path.basename(os.path.dirname(archived)) == "archive"
        assert not oversized.exists()

        summary = summarize_history(str(log_dir), recent_limit=5)
        assert summary["total_events"] == 3
        assert summary["total_boot_autoruns"] == 1
        assert summary["total_triggers"] == 2
        assert summary["total_real_shutdowns"] == 1
        assert summary["total_auto_cancelled_recoveries"] == 1
        assert summary["total_office_docs_saved"] == 3
        assert summary["total_apps_mitigated"] == 17

        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        cli_path = os.path.join(repo_root, "scripts", "bco_history_report.py")
        res = subprocess.run(
            [sys.executable, cli_path, "--log-dir", str(log_dir), "--export-md", "--json"],
            capture_output=True,
            text=True,
            check=True,
        )
        cli_payload = json.loads(res.stdout)
        assert cli_payload["total_real_shutdowns"] == 1
        md_file = log_dir / "BCO_History_Summary.md"
        assert md_file.exists()
        assert "BCO v1.1.1" in md_file.read_text(encoding="utf-8")

    def test_local_config_overlay_overrides_safe_public_defaults(self, tmp_path):
        # 1. Without local override -> stays safe default
        dir_no_local = tmp_path / "no_local"
        d1 = _make_isolated_daemon(dir_no_local, extra_cfg={"dry_run": True, "enable_os_shutdown": False})
        assert d1.dry_run is True
        assert d1.enable_os_shutdown is False
        assert d1.config_local_override_keys == []
        assert d1.build_live_snapshot()["config_local_override_active"] is False

        # 2. Valid local override -> overrides base and ignores _-prefixed keys
        dir_with_local = tmp_path / "with_local"
        dir_with_local.mkdir(parents=True, exist_ok=True)
        (dir_with_local / "orchestrator_config.local.json").write_text(
            json.dumps({"dry_run": False, "enable_os_shutdown": True, "_comment": "x"}),
            encoding="utf-8",
        )
        d2 = _make_isolated_daemon(dir_with_local, extra_cfg={"dry_run": True, "enable_os_shutdown": False})
        assert d2.dry_run is False
        assert d2.enable_os_shutdown is True
        assert "_comment" not in d2.config
        assert d2.config_local_override_keys == ["dry_run", "enable_os_shutdown"]
        assert d2.build_live_snapshot()["config_local_override_active"] is True

        # 3. Invalid JSON local override -> ignored safely, base kept
        dir_bad_local = tmp_path / "bad_local"
        dir_bad_local.mkdir(parents=True, exist_ok=True)
        bad_base = dir_bad_local / "orchestrator_config.json"
        bad_base.write_text("{}", encoding="utf-8")
        (dir_bad_local / "orchestrator_config.local.json").write_text("{invalid json", encoding="utf-8")
        sample_cfg = {"dry_run": True, "enable_os_shutdown": False}
        keys = apply_local_config_overlay(sample_cfg, str(bad_base))
        assert keys == []
        assert sample_cfg["dry_run"] is True
        assert sample_cfg["enable_os_shutdown"] is False

    def test_repo_public_config_is_safe_and_host_local_files_ignored(self):
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        public_cfg = json.load(
            open(os.path.join(repo_root, "config", "orchestrator_config.json"), "r", encoding="utf-8-sig")
        )
        assert public_cfg["dry_run"] is True
        assert public_cfg["enable_os_shutdown"] is False
        assert public_cfg["allowed_hostnames"] == []
        assert public_cfg["require_install_marker"] is False
        assert public_cfg["gateway_ip"] == "auto"

        gitignore_text = open(os.path.join(repo_root, ".gitignore"), "r", encoding="utf-8-sig").read()
        assert "config/installed_host.json" in gitignore_text
        assert "config/orchestrator_config.local.json" in gitignore_text

        example_path = os.path.join(repo_root, "config", "orchestrator_config.local.example.json")
        assert os.path.exists(example_path)
        example_cfg = json.load(open(example_path, "r", encoding="utf-8-sig"))
        assert example_cfg["enable_os_shutdown"] is False


class TestSleepResumeProtection:
    def test_suspend_runs_non_destructive_office_save_and_suppresses_triggers(self, tmp_path):
        daemon = _make_isolated_daemon(
            tmp_path,
            extra_cfg={"dry_run": False, "enable_os_shutdown": True, "pre_sleep_office_save": True},
        )
        daemon.contingency_state = "IDLE / ARMED"

        with patch(
            "src.bco_daemon.execute_office_rescue",
            return_value={"status": "COMPLETED", "total_documents_saved": 2, "total_errors": 0},
        ) as mock_rescue:
            res = daemon._handle_system_suspend("WM_POWERBROADCAST:PBT_APMSUSPEND")

        mock_rescue.assert_called_once_with(
            backup_dir=daemon.backup_dir,
            dry_run=False,
            close_apps=False,
        )
        assert res["skipped"] is False
        assert res["pre_sleep_docs_saved"] == 2
        assert res["timed_out"] is False
        assert daemon.system_suspended is True
        assert daemon.contingency_state == "SLEEP_SUSPENDED"
        assert daemon.should_skip_timeout_evaluation(time.perf_counter()) is True

        events = [
            json.loads(line)
            for line in open(daemon.history_jsonl_path, "r", encoding="utf-8")
            if line.strip()
        ]
        suspend_events = [e for e in events if e["event_type"] == "SYSTEM_SLEEP_SUSPEND"]
        assert len(suspend_events) == 1
        assert suspend_events[0]["details"]["pre_sleep_docs_saved"] == 2

    def test_resume_sets_grace_window_deduplicates_events_and_cancels_false_verify(self, tmp_path):
        daemon = _make_isolated_daemon(
            tmp_path,
            extra_cfg={"resume_grace_seconds": 30.0, "pre_sleep_office_save": False},
        )
        daemon._handle_system_suspend("WM_POWERBROADCAST:PBT_APMSUSPEND")

        first = daemon._handle_system_resume("WM_POWERBROADCAST:PBT_APMRESUMEAUTOMATIC")
        second = daemon._handle_system_resume("WM_POWERBROADCAST:PBT_APMRESUMESUSPEND")
        assert first is True
        assert second is False

        assert daemon.system_suspended is False
        assert daemon.contingency_state == "POST_RESUME_GRACE"
        assert daemon.should_skip_timeout_evaluation(time.perf_counter()) is True

        snap = daemon.build_live_snapshot()
        assert snap["in_resume_grace"] is True
        assert snap["resume_grace_remaining_sec"] > 0.0
        assert snap["last_resume_wib"]

        ok, reason = daemon.verify_before_trigger("PATH_B_TOTAL_POWER_LOSS")
        assert ok is False
        assert reason == "SLEEP_OR_RESUME_GRACE_ACTIVE"

        events = [
            json.loads(line)
            for line in open(daemon.history_jsonl_path, "r", encoding="utf-8")
            if line.strip()
        ]
        resume_events = [e for e in events if e["event_type"] == "SYSTEM_SLEEP_RESUME"]
        assert len(resume_events) == 1

    def test_post_resume_early_rearms_after_healthy_heartbeats_and_allows_subsequent_mains_fail(self, tmp_path):
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.bind(("127.0.0.1", 0))
        free_port = probe.getsockname()[1]
        probe.close()

        daemon = _make_isolated_daemon(
            tmp_path,
            extra_cfg={
                "udp_port": free_port,
                "resume_grace_seconds": 30.0,
                "countdown_recovery_heartbeats_required": 3,
                "pre_sleep_office_save": False,
            },
        )
        daemon._handle_system_suspend("WM_POWERBROADCAST:PBT_APMSUSPEND")
        daemon._handle_system_resume("WM_POWERBROADCAST:PBT_APMRESUMEAUTOMATIC")
        assert daemon.contingency_state == "POST_RESUME_GRACE"

        daemon.running = True
        listener = threading.Thread(target=daemon._udp_listener_worker, daemon=True)
        listener.start()
        try:
            time.sleep(0.2)
            sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                for seq in range(1, 4):
                    pkt = json.dumps({"seq": seq, "v_sense": 2.91, "grid_state": 1, "status": "HEALTHY"}).encode("utf-8")
                    sender.sendto(pkt, ("127.0.0.1", free_port))
                    time.sleep(0.05)

                deadline = time.perf_counter() + 2.0
                while time.perf_counter() < deadline and daemon.contingency_state != "IDLE / ARMED":
                    time.sleep(0.05)

                assert daemon.contingency_state == "IDLE / ARMED"
                assert daemon.resume_grace_until == 0.0
                assert daemon.first_heartbeat_received is True

                # Past the 2s immediate-resume guard, a genuine MAINS_FAIL must queue Path A immediately
                daemon._last_resume_handled_perf = time.perf_counter() - 5.0
                fail_pkt = json.dumps({"seq": 4, "v_sense": 0.4, "grid_state": 0, "status": "MAINS_FAIL"}).encode("utf-8")
                sender.sendto(fail_pkt, ("127.0.0.1", free_port))

                deadline = time.perf_counter() + 2.0
                while time.perf_counter() < deadline and daemon._pending_fast_path_reason is None:
                    time.sleep(0.05)

                assert daemon._pending_fast_path_reason == "FAST_PATH_MAINS_FAIL_PACKET"
            finally:
                sender.close()
        finally:
            daemon.running = False
            listener.join(timeout=2.0)

    def test_clock_jump_detector_handles_missed_wm_powerbroadcast(self, tmp_path):
        daemon = _make_isolated_daemon(
            tmp_path,
            extra_cfg={
                "auto_scan_on_startup": False,
                "resume_grace_seconds": 30.0,
                "sleep_clock_jump_threshold_seconds": 5.0,
                "pre_sleep_office_save": False,
            },
        )
        assert daemon.detect_sleep_clock_jump(10.0, 10.05, 1000.0, 1000.05) is None
        assert daemon.detect_sleep_clock_jump(10.0, 22.0, 1000.0, 1000.05) == 12.0
        assert daemon.detect_sleep_clock_jump(10.0, 10.05, 1000.0, 1045.0) == 45.0

        ticks = {"n": 0}

        def fake_jump(prev_p, now_p, prev_e, now_e):
            ticks["n"] += 1
            if ticks["n"] == 1:
                return 15.0
            if ticks["n"] >= 3:
                daemon.running = False
            return None

        daemon.detect_sleep_clock_jump = fake_jump
        daemon.trigger_mitigation_pipeline = MagicMock()

        with patch.object(daemon, "_should_start_tray", return_value=False), \
             patch.object(daemon, "_udp_listener_worker", return_value=None), \
             patch.object(daemon, "_gateway_watcher_worker", return_value=None), \
             patch("src.bco_daemon.verify_host_authorization", return_value=(True, "TEST_OK")):
            daemon.run_daemon()

        daemon.trigger_mitigation_pipeline.assert_not_called()
        assert daemon.last_sleep_duration_sec == 15.0
        events = [
            json.loads(line)
            for line in open(daemon.history_jsonl_path, "r", encoding="utf-8")
            if line.strip()
        ]
        jump_events = [
            e for e in events
            if e["event_type"] == "SYSTEM_SLEEP_RESUME" and e["details"].get("source") == "CLOCK_JUMP_DETECTED"
        ]
        assert len(jump_events) == 1

    def test_resume_grace_expiry_restores_blackout_protection(self, tmp_path):
        daemon = _make_isolated_daemon(
            tmp_path,
            extra_cfg={"resume_grace_seconds": 30.0, "require_heartbeat_to_arm": True, "pre_sleep_office_save": False},
        )
        daemon.first_heartbeat_received = True
        daemon._handle_system_resume("WM_POWERBROADCAST:PBT_APMRESUMEAUTOMATIC")
        now = time.perf_counter()
        assert daemon.should_skip_timeout_evaluation(now) is True

        # Fast-forward past grace expiry
        daemon.resume_grace_until = now - 1.0
        assert daemon.should_skip_timeout_evaluation(now) is False

    def test_history_summary_includes_sleep_suspend_and_resume_counts(self, tmp_path):
        import subprocess
        import sys
        from src.audit_logger import append_history_event, summarize_history

        log_dir = tmp_path / "Logs"
        append_history_event(str(log_dir), "SYSTEM_SLEEP_SUSPEND", "Entering S3", {"pre_sleep_docs_saved": 1})
        append_history_event(str(log_dir), "SYSTEM_SLEEP_RESUME", "Resumed from S3", {"sleep_duration_sec": 60.0})

        summary = summarize_history(str(log_dir), recent_limit=5)
        assert summary["total_sleep_suspends"] == 1
        assert summary["total_sleep_resumes"] == 1

        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        cli_path = os.path.join(repo_root, "scripts", "bco_history_report.py")
        res = subprocess.run(
            [sys.executable, cli_path, "--log-dir", str(log_dir), "--json"],
            capture_output=True,
            text=True,
            check=True,
        )
        payload = json.loads(res.stdout)
        assert payload["total_sleep_suspends"] == 1
        assert payload["total_sleep_resumes"] == 1

    def test_display_off_countdown_wakes_display_and_releases_on_cancel_or_expire(self, tmp_path):
        # 1. Default wake_display_on_countdown=True triggers triple-layer wake and releases on CANCELLED
        d_cancel = _make_isolated_daemon(tmp_path / "cancel_case", extra_cfg={"dry_run": True})
        assert d_cancel.wake_display_on_countdown is True
        assert d_cancel.build_live_snapshot()["wake_display_on_countdown"] is True

        modal_cancel = MagicMock()
        modal_cancel.run.return_value = "CANCELLED"
        with patch("gui_countdown.CountdownModal", return_value=modal_cancel), \
             patch("gui_countdown.wake_display_for_alert") as mock_wake, \
             patch("gui_countdown.release_display_wake") as mock_release:
            res_cancel = d_cancel.trigger_mitigation_pipeline(
                trigger_reason="VERIFIED_PATH_C_SENTRY_DISCONNECTED",
                respect_cooldown=False,
            )

        assert res_cancel is False
        mock_wake.assert_called_once()
        mock_release.assert_called_once()

        # 2. EXPIRED path wakes display, completes dry-run mitigation, records wake_display=True in audit, and releases
        d_expire = _make_isolated_daemon(tmp_path / "expire_case", extra_cfg={"dry_run": True})
        modal_expire = MagicMock()
        modal_expire.run.return_value = "EXPIRED"
        with patch("gui_countdown.CountdownModal", return_value=modal_expire), \
             patch("gui_countdown.wake_display_for_alert") as mock_wake, \
             patch("gui_countdown.release_display_wake") as mock_release, \
             patch("src.bco_daemon.execute_office_rescue", return_value={"status": "COMPLETED", "total_documents_saved": 0, "total_errors": 0}), \
             patch("src.bco_daemon.mitigate_processes", return_value={"status": "COMPLETED", "mitigated_count": 0, "mandatory_endtask_count": 0, "escalated_terminated_count": 0, "remaining_endtask_count": 0}):
            res_expire = d_expire.trigger_mitigation_pipeline(
                trigger_reason="VERIFIED_PATH_C_SENTRY_DISCONNECTED",
                respect_cooldown=False,
            )

        assert res_expire is True
        mock_wake.assert_called_once()
        mock_release.assert_called_once()
        audit_reports = list((tmp_path / "expire_case" / "backup" / "Logs").glob("BCO_Audit_*.json"))
        assert len(audit_reports) == 1
        audit_data = json.loads(audit_reports[0].read_text(encoding="utf-8-sig"))
        countdown_events = [
            ev for ev in audit_data["timeline"]
            if ev["phase"] == "PHASE_1_GUI" and ev["event"] == "COUNTDOWN_STARTED"
        ]
        assert len(countdown_events) == 1
        assert countdown_events[0]["details"]["wake_display"] is True

        # 3. Config opt-out wake_display_on_countdown=False skips wake & release completely
        d_off = _make_isolated_daemon(
            tmp_path / "optout_case",
            extra_cfg={"dry_run": True, "wake_display_on_countdown": False},
        )
        assert d_off.wake_display_on_countdown is False
        assert d_off.build_live_snapshot()["wake_display_on_countdown"] is False
        with patch("gui_countdown.CountdownModal", return_value=modal_cancel), \
             patch("gui_countdown.wake_display_for_alert") as mock_wake, \
             patch("gui_countdown.release_display_wake") as mock_release:
            res_off = d_off.trigger_mitigation_pipeline(
                trigger_reason="VERIFIED_PATH_C_SENTRY_DISCONNECTED",
                respect_cooldown=False,
            )

        assert res_off is False
        mock_wake.assert_not_called()
        mock_release.assert_not_called()





