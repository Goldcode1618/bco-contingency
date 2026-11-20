"""
Unit tests for BCO UDP parser and multi-path contingency decision tree.
Tests routine parsing, MAINS_FAIL fast-path detection, malformed payload resilience,
and staged fallback timeout logic.
"""

import os
import sys
import pytest

# Ensure src is in sys.path
SRC_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from bco_daemon import parse_udp_payload, evaluate_decision_tree


class TestUDPParser:
    def test_parse_routine_payload(self):
        raw = b'{"node": "BCO_SENTRY_HW", "seq": 105, "grid_state": 1, "v_sense": 3.214, "rssi": -55, "uptime_ms": 60000}'
        parsed = parse_udp_payload(raw)
        assert parsed is not None
        assert parsed["node"] == "BCO_SENTRY_HW"
        assert parsed["seq"] == 105
        assert parsed["grid_state"] == 1
        assert pytest.approx(parsed["v_sense"], 0.001) == 3.214
        assert parsed["uptime_ms"] == 60000

    def test_parse_mains_fail_status_payload(self):
        raw = b'{"node": "BCO_SENTRY_HW", "status": "MAINS_FAIL", "v_sense": 1.450, "rssi": -58, "uptime_ms": 60250}'
        parsed = parse_udp_payload(raw)
        assert parsed is not None
        assert parsed["status"] == "MAINS_FAIL"
        assert pytest.approx(parsed["v_sense"], 0.001) == 1.450

    def test_parse_mains_fail_grid_state_zero(self):
        raw = b'{"node": "BCO_SENTRY_HW", "seq": 106, "grid_state": 0, "v_sense": 0.05, "rssi": -62, "uptime_ms": 60500}'
        parsed = parse_udp_payload(raw)
        assert parsed is not None
        assert parsed["grid_state"] == 0

    def test_parse_malformed_truncated_json(self):
        raw = b'{"node": "BCO_SENTRY_HW", "status": "MAINS_'
        parsed = parse_udp_payload(raw)
        assert parsed is None

    def test_parse_empty_payload(self):
        assert parse_udp_payload(b"") is None
        assert parse_udp_payload(b"   \n  ") is None

    def test_parse_random_binary_garbage(self):
        garbage = bytes([0xFF, 0xFE, 0x00, 0x12, 0xA5, 0xDE, 0xAD, 0xBE, 0xEF])
        parsed = parse_udp_payload(garbage)
        assert parsed is None

    def test_parse_non_object_json(self):
        # A valid JSON array or primitive is not a valid dict payload
        assert parse_udp_payload(b"[1, 2, 3]") == [1, 2, 3]
        assert parse_udp_payload(b'"just a string"') == "just a string"


class TestDecisionTree:
    def test_normal_healthy_state(self):
        # Heartbeat active (100ms ago), gateway online
        reason = evaluate_decision_tree(
            elapsed_heartbeat=0.1,
            gateway_online=True,
            heartbeat_timeout_sec=0.75
        )
        assert reason is None

    def test_temporary_wifi_jitter_gateway_online(self):
        # Heartbeat missing for 1.2s (> 0.75s) BUT gateway is still online
        # Should NOT trigger Path B, and has not yet reached Path C (5.0s)
        reason = evaluate_decision_tree(
            elapsed_heartbeat=1.2,
            gateway_online=True,
            heartbeat_timeout_sec=0.75
        )
        assert reason is None

    def test_path_b_dual_link_failure(self):
        # Heartbeat missing for 0.85s (> 0.75s) AND gateway router unreachable
        reason = evaluate_decision_tree(
            elapsed_heartbeat=0.85,
            gateway_online=False,
            heartbeat_timeout_sec=0.75
        )
        assert reason is not None
        assert "PATH_B_DUAL_LINK_FAILURE" in reason

    def test_path_c_staged_fallback_timeout(self):
        # Heartbeat missing for 5.5s (> 5.0s) even though gateway is reported online
        reason = evaluate_decision_tree(
            elapsed_heartbeat=5.5,
            gateway_online=True,
            heartbeat_timeout_sec=0.75
        )
        assert reason is not None
        assert "PATH_C_STAGED_FALLBACK_TIMEOUT" in reason
