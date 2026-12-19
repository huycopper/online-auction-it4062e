#!/usr/bin/env python3
"""Unit test logic client không cần GUI và không cần server (chỉ dùng unittest).

    python3 tests/test_client_logic.py

Kiểm tra NetworkMonitor (khi nào báo cảnh báo mạng trễ) và protocol.py (escape, framing).
Không import PySide6, nên chạy được cả trong WSL không có GUI.
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "client"))

from auction_client import protocol  # noqa: E402
from auction_client.netmonitor import NetworkMonitor  # noqa: E402


class FakeClock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


class MonitorTest(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = FakeClock()
        self.calls: list[tuple[str, str, bool]] = []
        self.mon = NetworkMonitor(lambda key, level, title, text, sticky: self.calls.append((key, level, sticky)),
                                  self.clock)

    def keys(self) -> list[str]:
        return [c[0] for c in self.calls]

    def test_rtt_warns_once_and_uses_hysteresis(self) -> None:
        self.mon.on_rtt(0.2)
        self.assertEqual(self.calls, [])
        self.mon.on_rtt(1.2)
        self.assertEqual(self.calls, [("rtt", "warn", False)])
        for rtt in (1.1, 0.9, 1.2):                       # dao động quanh ngưỡng: không báo lại
            self.clock.advance(5)
            self.mon.on_rtt(rtt)
        self.assertEqual(len(self.calls), 1)

    def test_rtt_rearms_after_recovery_and_cooldown(self) -> None:
        self.mon.on_rtt(1.5)
        self.mon.on_rtt(0.3)                              # hồi phục
        self.mon.on_rtt(1.5)                              # chưa hết cooldown 30 s
        self.assertEqual(len(self.calls), 1)
        self.clock.advance(31)
        self.mon.on_rtt(1.5)
        self.assertEqual(len(self.calls), 2)

    def test_rtt_severe_is_error(self) -> None:
        self.mon.on_rtt(2.5)
        self.assertEqual(self.calls, [("rtt", "error", False)])

    def test_late_warning_once_per_item(self) -> None:
        self.mon.on_tick(5, True, 0.8)
        self.assertEqual(self.keys(), ["late"])
        self.assertEqual(self.calls[0][1], "error")
        self.mon.on_tick(4, True, 0.8)
        self.assertEqual(len(self.calls), 1)
        self.mon.on_new_item()
        self.mon.on_tick(5, True, 0.8)
        self.assertEqual(len(self.calls), 2)

    def test_late_not_for_fast_link_or_when_cannot_bid(self) -> None:
        self.mon.on_tick(5, True, 0.05)                   # mạng tốt: không báo
        self.mon.on_tick(5, False, 2.0)                   # chủ phòng không trả giá được
        self.mon.on_tick(None, True, 2.0)                 # không có món
        self.mon.on_tick(0, True, 2.0)                    # hết giờ rồi
        self.mon.on_tick(100, True, 2.0)                  # còn lâu
        self.assertEqual(self.calls, [])

    def test_late_rearms_after_extension(self) -> None:
        self.mon.on_tick(5, True, 0.8)
        self.mon.on_tick(40, True, 0.8)                   # bị gia hạn lên cao
        self.mon.on_tick(5, True, 0.8)
        self.assertEqual(self.keys(), ["late", "late"])

    def test_late_by_half_rtt_rule(self) -> None:
        self.mon.on_tick(2.4, True, 4.0)                  # 2.4 < 4.0/2 + 0.5
        self.assertEqual(self.keys(), ["late"])

    def test_stall_cooldown(self) -> None:
        self.mon.on_stalled(3.2)
        self.mon.on_stalled(4.0)
        self.assertEqual(self.keys(), ["stall"])
        self.clock.advance(16)
        self.mon.on_stalled(3.1)
        self.assertEqual(self.keys(), ["stall", "stall"])

    def test_loss_needs_two_issues_within_window(self) -> None:
        self.mon.on_link_issue("duplicate")
        self.assertEqual(self.calls, [])
        self.clock.advance(11)                            # ngoài cửa sổ 10 s
        self.mon.on_link_issue("gap")
        self.assertEqual(self.calls, [])
        self.clock.advance(3)
        self.mon.on_link_issue("duplicate")
        self.assertEqual(self.keys(), ["loss"])

    def test_disconnect_is_sticky_and_reconnect_is_ok(self) -> None:
        self.mon.on_connected()                           # lần đầu: không báo gì
        self.assertEqual(self.calls, [])
        self.mon.on_disconnected("Server đã đóng kết nối")
        self.assertEqual(self.calls, [("conn", "error", True)])
        self.mon.on_connected()
        self.assertEqual(self.calls[-1], ("conn", "ok", False))
        self.mon.on_connected()
        self.assertEqual(len(self.calls), 2)


class ProtocolTest(unittest.TestCase):
    def test_escape_roundtrip(self) -> None:
        for s in ("", "abc", "a|b", "a\\b", "line1\nline2", "\\p|\\n", "tiếng Việt | có dấu"):
            self.assertEqual(protocol.unescape(protocol.escape(s)), s)

    def test_build_and_parse(self) -> None:
        data = protocol.build(["CHAT", "xin chao|moi nguoi\nhai dong"])
        self.assertEqual(data, b"CHAT|xin chao\\pmoi nguoi\\nhai dong\n")
        self.assertEqual(protocol.parse(data[:-1]), ["CHAT", "xin chao|moi nguoi\nhai dong"])

    def test_bad_escape(self) -> None:
        with self.assertRaises(ValueError):
            protocol.unescape("a\\x")
        with self.assertRaises(ValueError):
            protocol.unescape("a\\")

    def test_line_limit(self) -> None:
        protocol.build(["CHAT", "a" * (protocol.MAX_LINE - 6)])        # vừa đủ 4096 byte
        with self.assertRaises(ValueError):
            protocol.build(["CHAT", "a" * protocol.MAX_LINE])

    def test_is_event(self) -> None:
        self.assertTrue(protocol.is_event(["EVT_CHAT", "1"]))
        self.assertFalse(protocol.is_event(["OK_CHAT"]))


if __name__ == "__main__":
    unittest.main()
