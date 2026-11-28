"""
Unit tests for BCO 4-Window Telemetry Cockpit (test_tui_cockpit.py)
"""

import time
from unittest.mock import patch
import pytest
from rich.panel import Panel
from rich.layout import Layout
from src.tui_cockpit import (
    CockpitState,
    discover_default_gateway,
    load_config,
    load_whitelist_summary,
    is_daemon_ipc_fresh,
    build_top_left_pane,
    build_top_right_pane,
    build_bottom_left_pane,
    build_bottom_right_pane,
    build_unified_layout,
    snap_console_window
)


class TestTUICockpit:
    def test_load_config_defaults_and_override(self):
        cfg = load_config()
        assert isinstance(cfg, dict)
        assert cfg.get("udp_port") == 50505
        gw = cfg.get("gateway_ip")
        assert isinstance(gw, str) and len(gw.split(".")) == 4
        assert cfg.get("startup_grace_seconds") == 15
        assert isinstance(cfg.get("dry_run"), bool)
        with patch("src.tui_cockpit.os.path.exists", return_value=False):
            assert load_config().get("dry_run") is True

    def test_cockpit_state_event_management(self):
        st = CockpitState()
        st.add_event("INFO", "Test event message")
        assert len(st.events) >= 1
        last_event = st.events[-1]
        assert last_event[1] == "INFO"
        assert "Test event message" in last_event[2]

        # Test dictionary export
        data = st.to_dict()
        assert "sentry_connected" in data
        assert "v_sense" in data
        assert "gateway_online" in data

    def test_build_quadrant_panes(self):
        p1 = build_top_left_pane()
        assert isinstance(p1, Panel)
        assert "KUADRAN 1" in str(p1.title)

        p2 = build_top_right_pane()
        assert isinstance(p2, Panel)
        assert "KUADRAN 2" in str(p2.title)

        p3 = build_bottom_left_pane()
        assert isinstance(p3, Panel)
        assert "KUADRAN 3" in str(p3.title)

        p4 = build_bottom_right_pane()
        assert isinstance(p4, Panel)
        assert "KUADRAN 4" in str(p4.title)

    def test_build_unified_layout_structure(self):
        layout = build_unified_layout()
        assert isinstance(layout, Layout)
        # Check sub-quadrant partitions exist
        assert layout["top_row"] is not None
        assert layout["bottom_row"] is not None
        assert layout["top_left"] is not None
        assert layout["top_right"] is not None
        assert layout["bottom_left"] is not None
        assert layout["bottom_right"] is not None

    def test_snap_console_window_invalid_name(self):
        res = snap_console_window("invalid_quadrant_name")
        assert res is False

    def test_whitelist_summary_and_ipc_freshness(self, tmp_path, monkeypatch):
        count, text = load_whitelist_summary()
        assert count > 50
        assert str(count) in text

        ipc_file = tmp_path / "bco_live_state.json"
        import json, time
        monkeypatch.setattr("src.tui_cockpit.LIVE_STATE_FILE", str(ipc_file))
        assert is_daemon_ipc_fresh() is False

        ipc_file.write_text(json.dumps({"timestamp_epoch": time.time()}), encoding="utf-8")
        assert is_daemon_ipc_fresh() is True

        ipc_file.write_text(json.dumps({"timestamp_epoch": time.time() - 10.0}), encoding="utf-8")
        assert is_daemon_ipc_fresh() is False

    def test_discover_default_gateway_parses_route_print_quickly(self):
        sample = """
===========================================================================
Active Routes:
Network Destination        Netmask          Gateway       Interface  Metric
          0.0.0.0          0.0.0.0      10.20.0.1      10.20.0.99     40
          0.0.0.0          0.0.0.0    192.168.50.1   192.168.50.10     15
===========================================================================
"""
        with patch("src.tui_cockpit.subprocess.check_output", return_value=sample):
            assert discover_default_gateway() == "192.168.50.1"

        t0 = time.perf_counter()
        gw = discover_default_gateway()
        assert len(gw.split(".")) == 4
        assert (time.perf_counter() - t0) < 1.0
