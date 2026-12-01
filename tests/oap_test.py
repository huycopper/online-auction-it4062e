#!/usr/bin/env python3
"""Kiểm thử server theo PROTOCOL.md v1.1, không cần GUI.

Chạy trong Linux/WSL, từ thư mục gốc của repo, sau khi `make` trong server/:

    python3 tests/oap_test.py                  # khoảng 40 giây
    python3 tests/oap_test.py --slow           # thêm phần đồng hồ 30 giây, khoảng 2 phút
    python3 tests/oap_test.py --server server/build-asan/server

Script tự bật server trên một cổng ngẫu nhiên với thư mục dữ liệu tạm, nên không
đụng tới data/ thật. Mỗi phần in PASS, hoặc dừng ở chỗ sai đầu tiên kèm đường dẫn log.

Mỗi Conn là một client giả giống client thật: một luồng đọc riêng, tự gửi ACK cho
event có số (mục 8) và tự gửi PING khi im lặng 10 giây (mục 11).
"""

from __future__ import annotations

import argparse
import os
import queue
import random
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

MULTI = {"OK_ROOMS", "OK_ITEMS", "OK_SEARCH", "OK_HISTORY", "OK_ROOM_RESULT"}


def unesc(s: str) -> str:
    out, i = [], 0
    while i < len(s):
        if s[i] == "\\":
            out.append({"\\": "\\", "p": "|", "n": "\n"}[s[i + 1]])
            i += 2
        else:
            out.append(s[i])
            i += 1
    return "".join(out)


class Conn:
    def __init__(self, port: int, name: str = ""):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        self.sock.settimeout(None)
        self.name = name
        self.auto_ack = True            # False: giả làm client bị rớt mạng (không ACK, không PING)
        self.room = 0
        self.last_seq = 0
        self.events: list[list[str]] = []
        self._q: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self._last_send = time.monotonic()
        self._pings = 0
        self._closed = threading.Event()
        threading.Thread(target=self._reader, daemon=True).start()
        threading.Thread(target=self._pinger, daemon=True).start()

    def send(self, line: str) -> None:
        with self._lock:
            self.sock.sendall(line.encode() + b"\n")
            self._last_send = time.monotonic()

    # ---- luồng đọc: thấy mọi dòng theo đúng thứ tự, nên giữ last_seq và gửi ACK ở đây
    def _reader(self) -> None:
        buf = b""
        while True:
            try:
                chunk = self.sock.recv(4096)
            except OSError:
                chunk = b""
            if not chunk:
                self._closed.set()
                self._q.put(None)
                return
            buf += chunk
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                f = [unesc(x) for x in raw.decode().split("|")]
                if f[0] == "OK_PONG" and self._pings:
                    self._pings -= 1                # PING của luồng giữ kết nối, không phải của test
                    continue
                self._track(f)
                self._q.put(f)

    def _track(self, f: list[str]) -> None:
        if f[0] == "OK_ROOM_CREATED":
            self.room, self.last_seq = int(f[1]), 0
        elif f[0] == "OK_JOINED":
            self.room = int(f[1])
            if f[7] == "0":
                self.last_seq = int(f[6])
        elif f[0] in ("OK_LEFT", "OK_LOGOUT"):
            self.room, self.last_seq = 0, 0
        elif f[0].startswith("EVT_") and f[0] != "EVT_KICKED" and f[1] != "0":
            if int(f[1]) == self.last_seq + 1:
                self.last_seq += 1
            if self.auto_ack:
                self._try_send(f"ACK|{f[2]}|{self.last_seq}")

    def _pinger(self) -> None:
        while not self._closed.wait(1):
            if self.auto_ack and time.monotonic() - self._last_send >= 10:
                self._pings += 1
                self._try_send("PING")

    def _try_send(self, line: str) -> None:
        try:
            self.send(line)
        except OSError:
            pass

    # ---- dùng trong test
    def _line(self, timeout: float) -> list[str] | None:
        try:
            f = self._q.get(timeout=max(0.0, timeout))
        except queue.Empty:
            return None
        if f is None:
            self._q.put(None)
            raise ConnectionError(f"{self.name}: server closed the connection")
        return f

    def req(self, line: str, timeout: float = 5) -> list[list[str]]:
        """Gửi một request, trả về các dòng response. Event tới trong lúc chờ thì cất đi."""
        self.send(line)
        out: list[list[str]] = []
        while True:
            f = self._line(timeout)
            assert f is not None, f"{self.name}: no response to {line!r}"
            if f[0].startswith("EVT_"):
                self.events.append(f)
                continue
            out.append(f)
            if out[0][0] in MULTI and not f[0].startswith("END_"):
                continue
            return out

    def ok(self, line: str) -> list[str]:
        r = self.req(line)
        assert r[0][0].startswith("OK_"), f"{self.name}: {line!r} -> {r[0]}"
        return r[0]

    def err(self, line: str, code: str) -> None:
        r = self.req(line)
        assert r[0][:2] == ["ERR", code], f"{self.name}: {line!r} -> {r[0]}, expected {code}"

    def event(self, kind: str, timeout: float = 5) -> list[str]:
        """Chờ event loại kind, lấy cái đã cất trước nếu có."""
        for i, f in enumerate(self.events):
            if f[0] == kind:
                return self.events.pop(i)
        end = time.monotonic() + timeout
        while True:
            f = self._line(end - time.monotonic())
            assert f is not None, f"{self.name}: no {kind} within {timeout}s"
            assert f[0].startswith("EVT_"), f"{self.name}: unexpected {f}"
            if f[0] == kind:
                return f
            self.events.append(f)

    def closed_within(self, seconds: float) -> bool:
        end = time.monotonic() + seconds
        try:
            while time.monotonic() < end:
                f = self._line(end - time.monotonic())
                if f is not None:
                    self.events.append(f)
        except ConnectionError:
            return True
        return False


class Server:
    def __init__(self, binary: str, data: str):
        self.binary, self.data = binary, data
        self.port = random.randint(20000, 40000)
        self.proc: subprocess.Popen | None = None

    def start(self) -> None:
        log = open(os.path.join(self.data, "stderr.txt"), "a")
        self.proc = subprocess.Popen([self.binary, str(self.port), self.data], stderr=log)
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=0.2).close()
                return
            except OSError:
                time.sleep(0.1)
        raise RuntimeError("server did not start")

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(signal.SIGINT)
            self.proc.wait(timeout=10)


def section(title: str) -> None:
    print(f"\n== {title}", flush=True)


def passed(what: str) -> None:
    print(f"  PASS {what}", flush=True)


def run(server: Server, slow: bool) -> None:
    P = server.port

    section("Framing và lỗi chung (mục 1, 2)")
    a = Conn(P, "an")
    a.err("HELLO", "E_UNKNOWN_CMD")
    a.err("LIST_ROOMS", "E_AUTH")
    a.err("LOGIN|an", "E_SYNTAX")
    a.err("REGISTER|an\\x|1234", "E_SYNTAX")
    a.send("")                                         # dòng rỗng: không trả lời
    a.sock.sendall(b"PI")                              # một dòng gửi làm hai lần
    time.sleep(0.2)
    a.sock.sendall(b"NG\r\n")                          # kết thúc bằng \r\n
    assert a._line(3) == ["OK_PONG"]
    passed("E_UNKNOWN_CMD, E_AUTH, E_SYNTAX, dòng rỗng, dòng bị cắt đôi, \\r\\n, PING khi chưa đăng nhập")

    section("Tài khoản và phiên (mục 4)")
    a.err("REGISTER|ab|1", "E_INVALID")
    a.ok("REGISTER|anh|pass_an")
    a.err("REGISTER|anh|x", "E_EXISTS")
    a.err("LOGIN|anh|wrong", "E_CREDENTIAL")
    a.err("LOGIN|nobody|x", "E_CREDENTIAL")
    r = a.ok("LOGIN|anh|pass_an")
    assert r[1] == "anh" and int(r[2]) > 0, r
    epoch = r[2]
    a.err("LOGIN|anh|pass_an", "E_ALREADY_LOGGED")
    a.err("REGISTER|an2|x", "E_ALREADY_LOGGED")
    b, c, d = Conn(P, "binh"), Conn(P, "chi"), Conn(P, "dung")
    for conn, user in ((b, "binh"), (c, "chi"), (d, "dung")):
        conn.ok(f"REGISTER|{user}|pw_{user}")
        assert conn.ok(f"LOGIN|{user}|pw_{user}")[2] == epoch
    passed("REGISTER, LOGIN có epoch, E_INVALID, E_EXISTS, E_CREDENTIAL, E_ALREADY_LOGGED")

    b2 = Conn(P, "binh-2")
    b2.ok("LOGIN|binh|pw_binh")
    assert b.event("EVT_KICKED")[1] == "logged in elsewhere"
    assert b.closed_within(4), "old connection must be closed after EVT_KICKED"
    b = b2
    b.name = "binh"
    passed("đăng nhập ở nơi khác: kết nối cũ nhận EVT_KICKED rồi bị đóng")

    section("Phòng (mục 5)")
    a.err("CREATE_ROOM|", "E_INVALID")
    room = int(a.ok("CREATE_ROOM|Do co Ha Noi")[1])
    a.err("CREATE_ROOM|Khac", "E_IN_ROOM")
    rows = a.req("LIST_ROOMS")
    assert rows[0] == ["OK_ROOMS", "1"] and rows[1][:5] == ["ROOM", str(room), "Do co Ha Noi", "anh", "WAITING"], rows
    assert rows[-1] == ["END_ROOMS"]
    c.err("JOIN_ROOM|999|0", "E_NOT_FOUND")
    c.err("JOIN_ROOM|x|0", "E_INVALID")
    j = c.ok(f"JOIN_ROOM|{room}|0")
    assert j[4:] == ["WAITING", "2", "0", "0"], j
    ev = c.event("EVT_USER_JOINED")
    assert ev[1:] == ["1", str(room), "chi", "2"], ev
    assert a.event("EVT_USER_JOINED")[3] == "chi"
    c.err(f"JOIN_ROOM|{room}|0", "E_IN_ROOM")
    b.ok(f"JOIN_ROOM|{room}|0")
    for conn in (a, b, c):
        assert conn.event("EVT_USER_JOINED")[1:4] == ["2", str(room), "binh"]
    passed("CREATE_ROOM, LIST_ROOMS, JOIN_ROOM có ev_seq/replay, EVT_USER_JOINED tới cả người vừa vào")

    section("Vật phẩm (mục 6)")
    b.err(f"ADD_ITEM|{room}|X||500000|0|120", "E_PERMISSION")
    a.err(f"ADD_ITEM|{room}|X||500000|505000|120", "E_INVALID")
    a.err(f"ADD_ITEM|{room}|X||500000|0|30", "E_INVALID")
    a.err("ADD_ITEM|999|X||500000|0|120", "E_NOT_FOUND")
    i1 = int(a.ok(f"ADD_ITEM|{room}|Binh gom|Gom Bat Trang\\pco|500000|3000000|120")[1])
    i2 = int(a.ok(f"ADD_ITEM|{room}|Dong ho cu|Dong ho co|200000|1000000|120")[1])
    i3 = int(a.ok(f"ADD_ITEM|{room}|Xoa toi|tam|100000|0|60")[1])
    a.ok(f"DEL_ITEM|{room}|{i3}")
    a.err(f"DEL_ITEM|{room}|{i3}", "E_NOT_FOUND")
    rows = a.req(f"LIST_ITEMS|{room}")
    assert rows[0] == ["OK_ITEMS", "2"] and rows[1][3] == "Gom Bat Trang|co", rows
    passed("ADD_ITEM (có \\p trong mô tả), DEL_ITEM, LIST_ITEMS, E_PERMISSION, E_INVALID, E_NOT_FOUND")

    section("Đấu giá (mục 7, 8)")
    b.err(f"START_AUCTION|{room}", "E_PERMISSION")
    a.ok(f"START_AUCTION|{room}")
    a.err(f"START_AUCTION|{room}", "E_ROOM_STATE")
    a.err(f"ADD_ITEM|{room}|Y||1|0|60", "E_ROOM_STATE")
    for conn in (a, b, c):
        ev = conn.event("EVT_ITEM_START")
        assert ev[1] == "3" and ev[3] == str(i1) and ev[9] == "-" and int(ev[10]) in (119, 120), ev
    b.err(f"BID|{i1}|505000", "E_BID_TOO_LOW")
    b.err(f"BID|{i2}|600000", "E_ITEM_CLOSED")
    assert b.ok(f"BID|{i1}|510000") == ["OK_BID", str(i1), "510000"]
    for conn in (a, b, c):
        ev = conn.event("EVT_NEW_BID")
        assert ev[1] == "4" and ev[4:6] == ["510000", "binh"], ev
    b.err(f"BID|{i1}|600000", "E_SELF_BID")
    a.err(f"BID|{i1}|600000", "E_PERMISSION")
    a.err(f"BUY_NOW|{i1}", "E_PERMISSION")
    d.err(f"BID|{i1}|600000", "E_NOT_IN_ROOM")
    c.ok(f"BID|{i1}|550000")
    for conn in (a, b, c):
        assert conn.event("EVT_NEW_BID")[5] == "chi"
    passed("START_AUCTION, EVT_ITEM_START, BID và mọi mã lỗi, EVT_NEW_BID tới cả phòng")

    section("v1.1: gửi lại khi thiếu ACK, gửi bù khi vào lại (mục 5, 8, 11)")
    d.ok(f"JOIN_ROOM|{room}|0")
    snap = d.event("EVT_ITEM_START")
    assert snap[1] == "0" and snap[8] == "550000" and snap[9] == "chi", snap
    for conn in (a, b, c, d):
        conn.event("EVT_USER_JOINED")
    passed("vào phòng đang đấu với last_seq=0: nhận ảnh chụp ev_seq=0 mang giá hiện tại")

    chi_last = c.last_seq
    c.auto_ack = False                                 # Chi "rớt mạng": không ACK, không PING
    b.ok(f"BID|{i1}|600000")
    t0 = time.monotonic()
    first = c.event("EVT_NEW_BID")
    again = c.event("EVT_NEW_BID", timeout=6)
    waited = time.monotonic() - t0
    assert again[1] == first[1] and 2.0 < waited < 6, (first, again, waited)
    passed(f"không ACK thì sau {waited:.1f} giây server gửi lại event {first[1]}")
    assert c.closed_within(15), "server must close a client that never ACKs"
    passed(f"gửi lại 3 lần vẫn không ACK thì server đóng kết nối, sau {time.monotonic() - t0:.0f} giây")
    for conn in (a, b, d):
        assert conn.event("EVT_USER_LEFT")[3] == "chi"

    c = Conn(P, "chi")
    assert c.ok("LOGIN|chi|pw_chi")[2] == epoch
    c.last_seq = chi_last
    j = c.ok(f"JOIN_ROOM|{room}|{chi_last}")
    assert j[7] == "1", j
    replay = [c.event("EVT_NEW_BID"), c.event("EVT_USER_LEFT")]
    assert int(replay[0][1]) == chi_last + 1 and replay[0][5] == "binh", replay
    assert c.event("EVT_USER_JOINED")[3] == "chi"
    time.sleep(0.3)
    assert c.last_seq == int(j[6]) + 1, (c.last_seq, j)
    for conn in (a, b, d):
        conn.event("EVT_USER_JOINED")
    passed(f"vào lại với last_seq={chi_last}: replay=1, nhận bù đúng thứ tự, dãy số liền mạch")

    section("Mua ngay, món kế tiếp, kết thúc (mục 7)")
    c.err(f"BUY_NOW|{i2}", "E_ITEM_CLOSED")
    assert c.ok(f"BUY_NOW|{i1}") == ["OK_BUY_NOW", str(i1), "3000000"]
    for conn in (a, b, c, d):
        sold = conn.event("EVT_ITEM_SOLD")
        assert sold[3:] == [str(i1), "3000000", "chi", "BUYNOW"], sold
        assert conn.event("EVT_ITEM_START")[3] == str(i2)
    d.ok(f"BID|{i2}|1000000")                          # BID ≥ giá mua ngay thì là mua ngay
    for conn in (a, b, c, d):
        assert conn.event("EVT_ITEM_SOLD")[6] == "BUYNOW"
        conn.event("EVT_AUCTION_END")
    rows = a.req("LIST_ROOMS")
    assert rows[1][4] == "FINISHED", rows
    passed("BUY_NOW, BID ≥ giá mua ngay, món kế tiếp tự lên sàn, EVT_AUCTION_END, phòng FINISHED")

    section("Tìm kiếm, lịch sử, kết quả (mục 9)")
    rows = a.req("SEARCH_ITEMS|bat trang")
    assert rows[0] == ["OK_SEARCH", "1"] and rows[1][4] == str(i1) and rows[1][6] == "SOLD", rows
    rows = c.req("HISTORY")
    assert rows[0] == ["OK_HISTORY", "1"] and rows[1][3:7] == [str(i1), "Binh gom", "3000000", "1"], rows
    rows = b.req("HISTORY")
    assert rows[0] == ["OK_HISTORY", "1"] and rows[1][6] == "0", rows
    rows = a.req(f"ROOM_RESULT|{room}")
    assert rows[0] == ["OK_ROOM_RESULT", "2"] and rows[2][4:] == ["1000000", "dung", "BUYNOW"], rows
    a.err("SEARCH_ITEMS|", "E_INVALID")
    passed("SEARCH_ITEMS, HISTORY (won=1 và won=0), ROOM_RESULT")

    section("Rời phòng, đăng xuất (mục 4, 5)")
    b.ok("LEAVE_ROOM")
    assert a.event("EVT_USER_LEFT")[3] == "binh"
    b.err("LEAVE_ROOM", "E_NOT_IN_ROOM")
    a.err(f"JOIN_ROOM|{room}|0", "E_IN_ROOM")
    c.ok("LOGOUT")
    assert a.event("EVT_USER_LEFT")[3] == "chi"
    c.err("LIST_ROOMS", "E_AUTH")
    c.ok("LOGIN|chi|pw_chi")
    passed("LEAVE_ROOM, LOGOUT kéo theo rời phòng, LOGIN lại trên cùng kết nối")

    if slow:
        section("Đồng hồ 30 giây (mục 7), khoảng 70 giây")
        b.events.clear()                               # bỏ event cũ của các phần trước
        c.events.clear()
        room2 = int(c.ok("CREATE_ROOM|Phong cham")[1])
        it = int(c.ok(f"ADD_ITEM|{room2}|Tranh|son mai|100000|0|60")[1])
        b.ok(f"JOIN_ROOM|{room2}|0")
        c.event("EVT_USER_JOINED")
        b.event("EVT_USER_JOINED")
        c.ok(f"START_AUCTION|{room2}")
        b.event("EVT_ITEM_START")
        warn = b.event("EVT_TIME_WARNING", timeout=35)
        assert warn[4] == "30", warn
        time.sleep(10)
        b.ok(f"BID|{it}|110000")
        bid = b.event("EVT_NEW_BID")
        assert bid[6] in ("29", "30"), bid
        ext = b.event("EVT_TIME_EXTENDED")
        assert ext[4] in ("29", "30"), ext
        sold = b.event("EVT_ITEM_SOLD", timeout=35)
        assert sold[5:] == ["binh", "AUCTION"], sold
        assert not any(e[0] == "EVT_TIME_WARNING" for e in b.events), b.events
        passed("cảnh báo lúc còn 30 giây, gia hạn khi trả giá, không cảnh báo lần hai, bán khi hết giờ")

    section("Tắt server và bật lại (mục 11)")
    server.stop()
    assert a.event("EVT_KICKED")[1] == "server shutdown"
    time.sleep(1.1)                                    # epoch tính theo giây
    server.start()
    a = Conn(server.port, "an")
    r = a.ok("LOGIN|anh|pass_an")
    assert r[2] != epoch, "epoch must change after restart"
    rows = a.req("LIST_ROOMS")
    assert rows[1][4] == "FINISHED", rows
    passed("EVT_KICKED|server shutdown, dữ liệu còn sau khi bật lại, epoch đổi")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default="server/build/server")
    ap.add_argument("--slow", action="store_true", help="thêm phần đồng hồ 30 giây")
    args = ap.parse_args()

    data = tempfile.mkdtemp(prefix="oap-test-")
    server = Server(os.path.abspath(args.server), data)
    server.start()
    try:
        run(server, args.slow)
    except (AssertionError, ConnectionError) as e:
        print(f"\nFAIL: {e}")
        print(f"Log của server: {data}/server.log")
        return 1
    finally:
        server.stop()
    print("\nTất cả đều PASS.")
    shutil.rmtree(data, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
