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
    configure_file_logging,
    discover_default_gateway,
    evaluate_decision_tree,
    parse_udp_payload,
    release_single_instance_mutex,
)


def _make_isolated_daemon(tmp_path, extra_cfg=None) -> MasterDaemon:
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

        vbs_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "run_bco_silent.vbs")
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
            # Wait until UDP listener binds
            time.sleep(0.25)
            # 1. First burst -> should trigger modal (CANCELLED -> enters 300s cooldown)
            send_mains_fail_burst()
            deadline = time.perf_counter() + 3.0
            while len(modal_threads) < 1 and time.perf_counter() < deadline:
                time.sleep(0.02)
            # Wait for cooldown to be recorded
            time.sleep(0.15)
            # 2. Second burst during cooldown -> MUST NOT trigger modal
            send_mains_fail_burst()
            time.sleep(0.2)
            assert len(modal_threads) == 1
            # 3. Expire cooldown and send third burst -> should trigger modal (EXPIRED -> daemon exits)
            daemon.abort_cooldown_until = 0.0
            send_mains_fail_burst()

        t_driver = threading.Thread(target=driver, daemon=True)
        with patch("src.bco_daemon._gateway_watcher_worker", create=True), \
             patch.object(daemon, "_gateway_watcher_worker", side_effect=lambda: None), \
             patch("src.bco_daemon.run_countdown_modal", side_effect=fake_modal), \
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
        vbs_text = open(os.path.join(root, "run_bco_silent.vbs"), "r", encoding="utf-8").read()
        assert "LIKE 'pythonw%.exe'" in vbs_text
        assert "LIKE 'python%.exe'" in vbs_text

        ps1_text = open(os.path.join(root, "scripts", "stop_bco.ps1"), "r", encoding="utf-8").read()
        match = re.search(r"-match '([^']+)'", ps1_text)
        assert match is not None
        pattern = match.group(1)
        for exe in ("python.exe", "pythonw.exe", "python3.12.exe", "pythonw3.12.exe", "wscript.exe"):
            assert re.match(pattern, exe, re.IGNORECASE), f"{exe} failed to match {pattern}"
        assert not re.match(pattern, "mypython.exe", re.IGNORECASE)
