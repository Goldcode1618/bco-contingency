"""
Unit tests for BCO WAITING_FOR_SENTRY monotonic watchdog, anti-spam cooldown,
backward-compatible reset_reason telemetry, and tray alert visualization.
"""

import json
import os
import socket
import sys
import threading
import time
from unittest.mock import MagicMock, patch

import pytest

SRC_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from bco_daemon import MasterDaemon
from tray_indicator import build_tray_tooltip, resolve_tray_state_key


def _make_daemon(tmp_path, extra_cfg=None) -> MasterDaemon:
    tmp_path.mkdir(parents=True, exist_ok=True)
    cfg = {
        "dry_run": True,
        "enable_os_shutdown": False,
        "udp_port": 0,
        "gateway_ip": "192.168.1.1",
        "heartbeat_timeout_ms": 750,
        "startup_grace_seconds": 15,
        "require_heartbeat_to_arm": True,
        "sentry_wait_alert_seconds": 60.0,
        "sentry_wait_alert_cooldown_seconds": 600.0,
        "backup_dir": str(tmp_path / "backup"),
    }
    if extra_cfg:
        cfg.update(extra_cfg)
    cfg_path = tmp_path / "orchestrator_config.json"
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    return MasterDaemon(config_path=str(cfg_path))


def _read_history_events(daemon: MasterDaemon):
    if not os.path.exists(daemon.history_jsonl_path):
        return []
    events = []
    with open(daemon.history_jsonl_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                events.append(json.loads(line))
    return events


class TestWaitingSentryWatchdog:
    def test_monotonic_clock_immune_to_ntp_wall_clock_jumps(self, tmp_path):
        daemon = _make_daemon(tmp_path)
        daemon._tray = MagicMock()
        daemon._reset_waiting_sentry_watchdog(now_mono=1000.0)

        # Simulate NTP jumping wall-clock forward/backward by 2 hours while monotonic advances only 30s
        with patch("bco_daemon.time.time", side_effect=[1800000000.0, 1800007200.0, 1799992800.0]):
            res = daemon.evaluate_waiting_sentry_watchdog(now_mono=1030.0)

        assert res is None
        assert daemon._sentry_wait_alert_active is False
        daemon._tray.notify.assert_not_called()
        assert _read_history_events(daemon) == []

    def test_initial_alert_at_60s_and_anti_spam_cooldown(self, tmp_path):
        daemon = _make_daemon(tmp_path)
        daemon._tray = MagicMock()
        daemon._reset_waiting_sentry_watchdog(now_mono=100.0)

        # Before 60s -> no alert
        assert daemon.evaluate_waiting_sentry_watchdog(now_mono=159.9) is None

        # At 60.5s -> initial alert + 1 structured history entry
        assert daemon.evaluate_waiting_sentry_watchdog(now_mono=160.5) == "INITIAL_ALERT"
        assert daemon._sentry_wait_alert_active is True
        assert daemon._sentry_wait_alert_count == 1
        assert daemon._tray.notify.call_count == 1
        assert daemon._tray.notify.call_args.kwargs.get("is_warning") is True

        # Inside 600s cooldown -> suppressed
        assert daemon.evaluate_waiting_sentry_watchdog(now_mono=300.0) is None
        assert daemon.evaluate_waiting_sentry_watchdog(now_mono=759.9) is None
        assert daemon._tray.notify.call_count == 1

        # At +600s -> reminder #2 (tray only, no duplicate history entry)
        assert daemon.evaluate_waiting_sentry_watchdog(now_mono=760.5) == "COOLDOWN_REMINDER"
        assert daemon._sentry_wait_alert_count == 2
        assert daemon._tray.notify.call_count == 2

        # At +1200s -> reminder #3 (max repeats = 3)
        assert daemon.evaluate_waiting_sentry_watchdog(now_mono=1360.5) == "COOLDOWN_REMINDER"
        assert daemon._sentry_wait_alert_count == 3
        assert daemon._tray.notify.call_count == 3

        # Further calls past max repeats -> silent
        assert daemon.evaluate_waiting_sentry_watchdog(now_mono=2500.0) is None
        assert daemon._tray.notify.call_count == 3

        events = _read_history_events(daemon)
        alert_events = [e for e in events if e["event_type"] == "SENTRY_WAIT_TIMEOUT_ALERT"]
        assert len(alert_events) == 1
        assert alert_events[0]["details"]["wait_duration_sec"] == pytest.approx(60.5, abs=0.2)
        assert alert_events[0]["details"]["cooldown_sec"] == 600.0

    def test_require_heartbeat_to_arm_keeps_boot_loop_protection_after_alert(self, tmp_path):
        daemon = _make_daemon(tmp_path)
        daemon._tray = MagicMock()
        daemon._reset_waiting_sentry_watchdog(now_mono=10.0)

        assert daemon.evaluate_waiting_sentry_watchdog(now_mono=75.0) == "INITIAL_ALERT"
        # Even after watchdog fires, shutdown evaluation must stay skipped until first heartbeat
        assert daemon.first_heartbeat_received is False
        assert daemon.should_skip_timeout_evaluation(time.perf_counter() + 120.0) is True

    def test_resolved_event_and_reset_reason_on_first_udp_heartbeat(self, tmp_path):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]

        daemon = _make_daemon(tmp_path, extra_cfg={"udp_port": port})
        daemon._tray = MagicMock()
        daemon.running = True
        daemon._reset_waiting_sentry_watchdog(now_mono=time.monotonic() - 65.0)
        assert daemon.evaluate_waiting_sentry_watchdog() == "INITIAL_ALERT"

        t_udp = threading.Thread(target=daemon._udp_listener_worker, daemon=True)
        t_udp.start()
        time.sleep(0.15)

        try:
            payload = {
                "node": "BCO_SENTRY_HW",
                "seq": 0,
                "grid_state": 1,
                "v_sense": 2.922,
                "rssi": -49,
                "uptime_ms": 1200,
                "reset_reason": "BROWNOUT",
            }
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
                sender.sendto(json.dumps(payload).encode("utf-8"), ("127.0.0.1", port))

            deadline = time.monotonic() + 2.0
            while not daemon.first_heartbeat_received and time.monotonic() < deadline:
                time.sleep(0.05)

            assert daemon.first_heartbeat_received is True
            assert daemon.contingency_state == "IDLE / ARMED"
            assert daemon._sentry_wait_alert_active is False

            snap = daemon.build_live_snapshot()
            assert snap["sentry_wait_alert_active"] is False
            assert snap["sentry_wait_elapsed_sec"] == 0.0
            assert snap["sentry_reset_reason"] == "BROWNOUT"

            events = _read_history_events(daemon)
            armed_ev = [e for e in events if e["event_type"] == "SENTRY_ARMED"]
            resolved_ev = [e for e in events if e["event_type"] == "SENTRY_WAIT_RESOLVED"]
            assert len(armed_ev) == 1
            assert armed_ev[0]["details"]["reset_reason"] == "BROWNOUT"
            assert armed_ev[0]["details"]["wait_alert_resolved"] is True
            assert len(resolved_ev) == 1
            assert resolved_ev[0]["details"]["reset_reason"] == "BROWNOUT"
            assert resolved_ev[0]["details"]["waited_sec"] >= 60.0

            # Final tray notification should be non-warning recovery
            assert daemon._tray.notify.call_count == 2
            assert daemon._tray.notify.call_args.kwargs.get("is_warning") is False
        finally:
            daemon.running = False
            t_udp.join(timeout=1.0)

    def test_backward_compatible_v12_payload_without_reset_reason(self, tmp_path):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]

        daemon = _make_daemon(tmp_path, extra_cfg={"udp_port": port})
        daemon._tray = MagicMock()
        daemon.running = True
        daemon._reset_waiting_sentry_watchdog()

        t_udp = threading.Thread(target=daemon._udp_listener_worker, daemon=True)
        t_udp.start()
        time.sleep(0.15)

        try:
            legacy_payload = {
                "node": "BCO_SENTRY_HW",
                "seq": 0,
                "grid_state": 1,
                "v_sense": 2.922,
                "rssi": -50,
                "uptime_ms": 900,
            }
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
                sender.sendto(json.dumps(legacy_payload).encode("utf-8"), ("127.0.0.1", port))

            deadline = time.monotonic() + 2.0
            while not daemon.first_heartbeat_received and time.monotonic() < deadline:
                time.sleep(0.05)

            assert daemon.first_heartbeat_received is True
            snap = daemon.build_live_snapshot()
            assert snap["sentry_reset_reason"] == ""
            events = _read_history_events(daemon)
            armed_ev = [e for e in events if e["event_type"] == "SENTRY_ARMED"]
            assert len(armed_ev) == 1
            assert "reset_reason" not in armed_ev[0]["details"]
        finally:
            daemon.running = False
            t_udp.join(timeout=1.0)

    def test_tray_indicator_shows_verifying_and_timeout_label(self):
        snap = {
            "sentry_connected": False,
            "sentry_wait_alert_active": True,
            "contingency_state": "WAITING_FOR_SENTRY",
            "gateway_online": True,
            "dry_run": False,
            "system_health": {
                "active_time_hms": "00:01:05",
                "desktop_condition": "NORMAL",
                "cpu_percent": 12.0,
                "ram_percent": 45.0,
            },
        }
        assert resolve_tray_state_key(snap) == "VERIFYING"
        tip = build_tray_tooltip(snap)
        assert "ESP32 Timeout >60s" in tip
