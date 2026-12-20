#!/usr/bin/env python3
"""Test NetThread (tầng mạng của client) với một server giả viết bằng Python, không cần GUI.

    client/.venv/Scripts/python tests/test_net_thread.py

Kiểm tra: request treo quá 3 giây phát `stalled`, event trùng và hụt số phát `link_issue`,
`--fake-delay-ms` làm tăng RTT đo được nhưng không làm chậm ACK, PING 5 giây khi ở trong phòng.
"""

from __future__ import annotations

import os
import socket
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "client"))

from PySide6.QtCore import QCoreApplication  # noqa: E402

from auction_client import net  # noqa: E402

app = QCoreApplication.instance() or QCoreApplication([])


class FakeServer:
    """Nhận một kết nối, trả lời đúng các lệnh mà test cần. Ghi lại mọi dòng nhận được."""

    def __init__(self) -> None:
        self.lsock = socket.socket()
        self.lsock.bind(("127.0.0.1", 0))
        self.lsock.listen(1)
        self.port = self.lsock.getsockname()[1]
        self.received: list[tuple[float, str]] = []
        self.slow_seconds = 0.0
        self.extra_after_join: list[str] = []
        self.conn: socket.socket | None = None
        threading.Thread(target=self._run, daemon=True).start()

    def _send(self, line: str) -> None:
        assert self.conn is not None
        self.conn.sendall(line.encode() + b"\n")

    def _run(self) -> None:
        conn, _ = self.lsock.accept()
        self.conn = conn
        buf = b""
        while True:
            try:
                chunk = conn.recv(4096)
            except OSError:
                return
            if not chunk:
                return
            buf += chunk
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                line = raw.decode()
                self.received.append((time.monotonic(), line))
                cmd = line.split("|")[0]
                if cmd == "PING":
                    self._send("OK_PONG")
                elif cmd == "SLOW":
                    time.sleep(self.slow_seconds)
                    self._send("OK_SLOW")
                elif cmd == "LOGIN":
                    self._send("OK_LOGIN|binh|1700000000")
                elif cmd == "JOIN_ROOM":
                    self._send("OK_JOINED|1|R|anh|RUNNING|1|0|0")
                    self._send("EVT_USER_JOINED|1|1|binh|1")
                    for extra in self.extra_after_join:
                        self._send(extra)

    def close(self) -> None:
        for s in (self.conn, self.lsock):
            if s is not None:
                try:
                    s.close()
                except OSError:
                    pass


def pump(seconds: float, until=lambda: False) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        app.processEvents()
        time.sleep(0.01)


class NetThreadTest(unittest.TestCase):
    def start(self, server: FakeServer, fake_delay: float = 0.0) -> net.NetThread:
        t = net.NetThread("127.0.0.1", server.port)
        t.fake_delay = fake_delay
        self.log: dict[str, list] = {"response": [], "event": [], "stalled": [], "link": [], "rtt": []}
        t.response.connect(lambda i, lines: self.log["response"].append((i, lines)))
        t.event.connect(lambda f: self.log["event"].append(f))
        t.stalled.connect(lambda w: self.log["stalled"].append(w))
        t.link_issue.connect(lambda k: self.log["link"].append(k))
        t.rtt_changed.connect(lambda r: self.log["rtt"].append(r))
        t.start()
        self.addCleanup(t.stop)
        self.addCleanup(server.close)
        return t

    def test_stalled_signal_fires_once_for_a_slow_request(self) -> None:
        server = FakeServer()
        server.slow_seconds = 3.6
        t = self.start(server)
        pump(1.0)
        t.request(["SLOW"])
        pump(6.0, lambda: bool(self.log["response"]))
        self.assertEqual(len(self.log["stalled"]), 1)
        self.assertGreater(self.log["stalled"][0], net.STALL_WARN)
        self.assertEqual(self.log["response"][0][1], [["OK_SLOW"]])

    def test_duplicate_and_gap_events_raise_link_issue(self) -> None:
        server = FakeServer()
        server.extra_after_join = ["EVT_USER_JOINED|1|1|binh|1",      # trùng: server gửi lại
                                   "EVT_USER_JOINED|5|1|chi|2"]       # hụt số: thiếu 2..4
        t = self.start(server)
        pump(1.0)
        t.request(["JOIN_ROOM", "1", "0"])
        pump(3.0, lambda: len(self.log["link"]) >= 2)
        self.assertEqual(self.log["link"], ["duplicate", "gap"])
        self.assertEqual([e[1] for e in self.log["event"]], ["1"])    # chỉ áp dụng đúng một lần
        acks = [line for _, line in server.received if line.startswith("ACK")]
        self.assertTrue(acks and all(a == "ACK|1|1" for a in acks), acks)

    def test_fake_delay_raises_rtt_and_does_not_delay_ack(self) -> None:
        server = FakeServer()
        t = self.start(server, fake_delay=0.4)
        pump(1.0)
        t.request(["LOGIN", "binh", "x"])
        pump(3.0, lambda: bool(self.log["response"]))
        self.assertGreaterEqual(t.rtt, 0.4)                            # RTT gồm cả độ trễ giả lập
        server.extra_after_join = []
        t.request(["JOIN_ROOM", "1", "0"])
        pump(3.0, lambda: len(self.log["response"]) >= 2)
        join_sent = [ts for ts, line in server.received if line.startswith("JOIN_ROOM")][0]
        ack_at = [ts for ts, line in server.received if line.startswith("ACK")]
        self.assertTrue(ack_at)
        self.assertLess(ack_at[0] - join_sent, 0.4, "ACK must not be delayed by --fake-delay-ms")

    def test_events_are_acked_while_a_request_is_held_by_fake_delay(self) -> None:
        """v1.2.1: --fake-delay-ms không còn sleep() trong luồng mạng, nên trong lúc một request
        đang bị giữ, event vẫn được đọc và ACK ngay (trước đây ACK phải chờ hết độ trễ)."""
        server = FakeServer()
        t = self.start(server, fake_delay=1.5)
        pump(1.0)
        t.request(["JOIN_ROOM", "1", "0"])
        pump(4.0, lambda: bool(self.log["response"]))
        pump(0.3)
        t.request(["LIST_ROOMS"])                      # bị giữ 1,5 giây
        pump(0.3)
        pushed = time.monotonic()
        server._send("EVT_CHAT|2|1|anh|1700000000|xin chao")
        pump(0.6)
        acks = [ts for ts, line in server.received if line == "ACK|1|2"]
        self.assertTrue(acks, "event must be ACKed while the request is still held")
        self.assertLess(acks[0] - pushed, 0.4)
        self.assertFalse([1 for _, line in server.received if line == "LIST_ROOMS"],
                         "the held request must not be sent before its delay is over")
        pump(1.5)
        self.assertTrue([1 for _, line in server.received if line == "LIST_ROOMS"])

    def test_ping_interval_is_shorter_inside_a_room(self) -> None:
        server = FakeServer()
        t = self.start(server)
        pump(1.0)
        t.request(["JOIN_ROOM", "1", "0"])
        pump(net.PING_IN_ROOM + 2.5)
        pings = [ts for ts, line in server.received if line == "PING"]
        self.assertTrue(pings, "client must ping while idle in a room")
        joined_at = [ts for ts, line in server.received if line.startswith("JOIN_ROOM")][0]
        self.assertLess(pings[0] - joined_at, net.PING_IN_ROOM + 1.5)
        self.assertLess(net.PING_IN_ROOM, net.PING_INTERVAL)


if __name__ == "__main__":
    unittest.main()
