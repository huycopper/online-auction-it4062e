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


def drain(*conns: Conn) -> None:
    """Bỏ mọi event còn tồn trong hàng đợi của các kết nối (để test sau không bị nhiễu)."""
    for conn in conns:
        while True:
            try:
                f = conn._line(0.4)
            except ConnectionError:
                break
            if f is None:
                break
        conn.events.clear()


def next_bids(conn: Conn, n: int) -> list[tuple[str, str]]:
    """n event EVT_NEW_BID kế tiếp, dạng (giá, người trả)."""
    return [(e[4], e[5]) for e in (conn.event("EVT_NEW_BID") for _ in range(n))]


def run_v12(server: Server, slow: bool) -> None:
    """TIME_LEFT, CHAT, AUTO_BID (PROTOCOL.md v1.2 mục 7, 10)."""
    P = server.port
    e1, e2, e3, e4 = (Conn(P, f"eva{i}") for i in range(1, 5))
    for i, conn in enumerate((e1, e2, e3, e4), 1):
        conn.ok(f"REGISTER|eva{i}|pw")
        conn.ok(f"LOGIN|eva{i}|pw")

    section("v1.2: CHAT (mục 10)")
    e1.err("TIME_LEFT", "E_NOT_IN_ROOM")
    room = int(e1.ok("CREATE_ROOM|Phong v12")[1])
    e1.err("TIME_LEFT", "E_ROOM_STATE")
    e1.err("CHAT", "E_SYNTAX")
    e2.err("CHAT|", "E_INVALID")                       # E_INVALID đứng trước E_NOT_IN_ROOM
    e2.err("CHAT|hello", "E_NOT_IN_ROOM")
    e1.err("CHAT|   ", "E_INVALID")
    e1.err("CHAT|" + "a" * 501, "E_INVALID")
    e1.err("CHAT|co\x01dieu khien", "E_INVALID")
    assert e1.ok("CHAT|xin chao\\pmoi nguoi") == ["OK_CHAT"]
    ev = e1.event("EVT_CHAT")                          # người gửi cũng nhận, có ev_seq
    assert ev[1] == "1" and ev[2:4] == [str(room), "eva1"] and ev[5] == "xin chao|moi nguoi", ev
    assert int(ev[4]) > 0
    j = e2.ok(f"JOIN_ROOM|{room}|0")
    assert j[7] == "0", j
    hist = e2.event("EVT_CHAT")                        # lịch sử gửi riêng, ev_seq = 0
    assert hist[1] == "0" and hist[3] == "eva1" and hist[5] == "xin chao|moi nguoi", hist
    e2.event("EVT_USER_JOINED")
    e1.event("EVT_USER_JOINED")
    passed("CHAT: mọi mã lỗi, \\p trong nội dung, EVT_CHAT có ev_seq, người vào sau nhận lịch sử ev_seq=0")

    for k in range(5):
        e2.ok(f"CHAT|tin so {k}")
    e2.err("CHAT|tin thu sau", "E_RATE_LIMIT")
    passed("CHAT: 5 tin trong 10 giây, tin thứ 6 bị E_RATE_LIMIT")

    log = open(os.path.join(server.data, "server.log"), encoding="utf-8").read()
    assert "xin chao" not in log and "tin so" not in log, "chat content must not be logged"
    assert "CHAT len=" in log, "CHAT must be logged with its length"
    passed("server.log ghi CHAT len=..., không ghi nội dung chat")

    j = e3.ok(f"JOIN_ROOM|{room}|0")
    e3.event("EVT_USER_JOINED")
    time.sleep(0.4)
    last = e3.last_seq
    e3.sock.shutdown(socket.SHUT_RDWR)                 # e3 rớt mạng
    e3.sock.close()
    e1.event("EVT_USER_LEFT")
    e1.ok("CHAT|tin e3 bi lo")
    e3 = Conn(P, "eva3")
    e3.ok("LOGIN|eva3|pw")
    e3.last_seq = last
    j = e3.ok(f"JOIN_ROOM|{room}|{last}")
    assert j[7] == "1", j
    lost = e3.event("EVT_CHAT")
    assert lost[1] != "0" and lost[3] == "eva1" and lost[5] == "tin e3 bi lo", lost
    passed("rớt mạng rồi vào lại: tin chat lỡ được gửi bù với số thật, không phải bản ev_seq=0")

    e4.ok(f"JOIN_ROOM|{room}|0")
    drain(e1, e2, e3, e4)

    section("v1.2: TIME_LEFT và AUTO_BID (mục 7, 10)")
    item = int(e1.ok(f"ADD_ITEM|{room}|Tranh v12|son dau|500000|3000000|120")[1])
    e1.ok(f"START_AUCTION|{room}")
    drain(e1, e2, e3, e4)
    r = e2.ok("TIME_LEFT")
    assert r[:3] == ["OK_TIME_LEFT", str(room), str(item)] and 114 <= int(r[3]) <= 120, r
    assert 114000 < int(r[4]) <= 120000 and r[5:] == ["500000", "-"], r
    assert int(r[3]) == int(r[4]) // 1000, r                           # v1.2.1: làm tròn xuống
    passed("TIME_LEFT: số giây (làm tròn xuống), mili giây, giá và người dẫn")

    e1.err(f"AUTO_BID|{item}|600000", "E_PERMISSION")
    e2.err(f"AUTO_BID|{item}|505000", "E_BID_TOO_LOW")
    e2.err(f"AUTO_BID|{item}|3000000", "E_AUTO_MAX")
    e2.err("AUTO_BID|999|600000", "E_ITEM_CLOSED")
    e2.err("AUTO_BID|x|600000", "E_INVALID")
    e2.err(f"AUTO_BID_CANCEL|{item}", "E_NOT_FOUND")
    passed("AUTO_BID: E_PERMISSION, E_BID_TOO_LOW, E_AUTO_MAX, E_ITEM_CLOSED, E_INVALID, E_NOT_FOUND")

    assert e2.ok(f"AUTO_BID|{item}|600000") == ["OK_AUTO_BID", str(item), "600000"]
    assert next_bids(e4, 1) == [("510000", "eva2")]
    assert e3.ok(f"BID|{item}|550000") == ["OK_BID", str(item), "550000"]
    assert next_bids(e4, 2) == [("550000", "eva3"), ("560000", "eva2")]
    passed("auto-bid trả hộ ngay giá khởi điểm + 10000, rồi đáp trả lượt giá tay (OK_BID đi trước)")

    assert e3.ok(f"AUTO_BID|{item}|650000") == ["OK_AUTO_BID", str(item), "650000"]
    assert next_bids(e4, 1) == [("610000", "eva3")]      # chỉ MỘT lượt, không phải 5 lượt +10000
    assert e2.ok(f"AUTO_BID_STATUS|{item}") == ["OK_AUTO_BID_STATUS", str(item), "0"]
    passed("hai auto-bid đấu nhau: nén thành một lượt 610000, auto-bid bị vượt trần tự xóa")

    assert e4.ok(f"AUTO_BID|{item}|640000")[0] == "OK_AUTO_BID"
    assert next_bids(e4, 2) == [("640000", "eva4"), ("650000", "eva3")]
    assert e3.ok(f"AUTO_BID_STATUS|{item}")[2] == "650000"
    e4.err(f"AUTO_BID_CANCEL|{item}", "E_NOT_FOUND")  # đã tự xóa vì bị vượt
    assert e3.ok(f"AUTO_BID_CANCEL|{item}") == ["OK_AUTO_BID_CANCEL", str(item)]
    passed("người thách đấu thua trần: hai lượt (e4 rồi e3 thắng 650000), STATUS và CANCEL đúng")

    assert e2.ok(f"BUY_NOW|{item}") == ["OK_BUY_NOW", str(item), "3000000"]
    sold = e4.event("EVT_ITEM_SOLD")
    assert sold[3:] == [str(item), "3000000", "eva2", "BUYNOW"], sold
    bids = open(os.path.join(server.data, "bids.txt"), encoding="utf-8").read().splitlines()
    autos = [b.split("|")[2:4] for b in bids if b.endswith("|AUTO")]
    assert autos == [["eva2", "510000"], ["eva2", "560000"], ["eva3", "610000"], ["eva4", "640000"],
                     ["eva3", "650000"]], autos
    rows = e3.req("HISTORY")
    assert any(row[3] == str(item) for row in rows[1:-1]), rows
    passed("bids.txt ghi các lượt kind AUTO, HISTORY tính auto-bid là có tham gia")

    drain(e1, e2, e3, e4)
    for conn in (e1, e2, e3, e4):
        conn.ok("LEAVE_ROOM")
    room2 = int(e1.ok("CREATE_ROOM|Phong v12 b")[1])
    item2 = int(e1.ok(f"ADD_ITEM|{room2}|Dong ho v12|co|100000|0|60")[1])
    for conn in (e2, e3, e4):
        conn.ok(f"JOIN_ROOM|{room2}|0")
    e1.ok(f"START_AUCTION|{room2}")
    drain(e1, e2, e3, e4)

    assert e2.ok(f"AUTO_BID|{item2}|300000")[0] == "OK_AUTO_BID"
    assert next_bids(e3, 1) == [("110000", "eva2")]
    e2.ok("LEAVE_ROOM")                                # rời phòng có chủ ý thì hủy auto-bid
    e2.ok(f"JOIN_ROOM|{room2}|0")
    assert e2.ok(f"AUTO_BID_STATUS|{item2}")[2] == "0"
    drain(e2, e3, e4)
    assert e3.ok(f"BID|{item2}|120000")[0] == "OK_BID"
    assert next_bids(e4, 1) == [("120000", "eva3")]      # không có ai trả hộ
    drain(e3)                                          # bỏ bản EVT_NEW_BID của chính e3
    passed("LEAVE_ROOM hủy auto-bid")

    assert e4.ok(f"AUTO_BID|{item2}|400000")[0] == "OK_AUTO_BID"
    assert next_bids(e3, 1) == [("130000", "eva4")]
    e4.sock.shutdown(socket.SHUT_RDWR)                 # mất kết nối, không LEAVE_ROOM
    e4.sock.close()
    e3.err(f"BID|{item2}|120000", "E_BID_TOO_LOW")
    assert e3.ok(f"BID|{item2}|140000")[0] == "OK_BID"
    assert next_bids(e3, 2) == [("140000", "eva3"), ("150000", "eva4")]
    passed("mất kết nối không hủy auto-bid: e4 vẫn được trả hộ 150000")

    if slow:
        section("v1.2: auto-bid + gia hạn 30 giây (--slow)")
        drain(e1, e3)
        e3.event("EVT_TIME_WARNING", timeout=65)
        assert e3.ok(f"BID|{item2}|160000")[0] == "OK_BID"
        assert next_bids(e3, 2) == [("160000", "eva3"), ("170000", "eva4")]
        e3.event("EVT_TIME_EXTENDED")
        e3.event("EVT_TIME_EXTENDED")
        passed("lượt trả hộ trong 30 giây cuối cũng gia hạn đồng hồ")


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
        assert warn[4] in ("29", "30"), warn            # v1.2.1: làm tròn xuống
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

    run_v12(server, slow)
    run_v121(server, slow)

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


def run_v121(server: Server, slow: bool) -> None:
    """Sửa lỗi v1.2.1: luật hòa trần, auto-bid khi sang phòng khác, khóa thư mục dữ liệu,
    giới hạn chống lạm dụng, giới hạn số lần gia hạn (PROTOCOL.md v1.2.1)."""
    P = server.port
    section("v1.2.1: auto-bid hòa trần, sang phòng khác")
    f1, f2, f3 = (Conn(P, f"fay{i}") for i in range(1, 4))
    for i, conn in enumerate((f1, f2, f3), 1):
        conn.ok(f"REGISTER|fay{i}|pw")
        conn.ok(f"LOGIN|fay{i}|pw")
    room = int(f1.ok("CREATE_ROOM|Phong v121")[1])
    item = int(f1.ok(f"ADD_ITEM|{room}|Hoa tie|x|100000|0|120")[1])
    for conn in (f2, f3):
        conn.ok(f"JOIN_ROOM|{room}|0")
    f1.ok(f"START_AUCTION|{room}")
    drain(f1, f2, f3)
    f2.ok(f"AUTO_BID|{item}|160000")
    assert next_bids(f1, 1) == [("110000", "fay2")]
    # Cùng trần 160000, (160000 - 110000) / 10000 = 5 là số lẻ: trước v1.2.1 người thách đấu thắng
    f3.ok(f"AUTO_BID|{item}|160000")
    assert next_bids(f1, 2) == [("140000", "fay3"), ("150000", "fay2")]
    assert f2.ok("TIME_LEFT")[6] == "fay2"
    assert f3.ok(f"AUTO_BID_STATUS|{item}")[2] == "160000"   # vẫn còn, chỉ không giành được dẫn
    passed("hòa trần: người đang dẫn thắng 150000 dù số bước lẻ, auto-bid của người thua vẫn còn")

    drain(f1, f2, f3)
    f2.sock.shutdown(socket.SHUT_RDWR)                 # rớt mạng, auto-bid còn ở phòng cũ
    f2.sock.close()
    f2 = Conn(P, "fay2b")
    f2.ok("LOGIN|fay2|pw")
    f2.ok("CREATE_ROOM|Phong khac")                     # tạo phòng mới cũng là sang phòng khác
    assert f2.ok(f"AUTO_BID_STATUS|{item}")[2] == "0"   # auto-bid ở phòng cũ đã bị hủy
    drain(f1, f3)
    f3.ok(f"BID|{item}|160000")
    assert next_bids(f1, 1) == [("160000", "fay3")]
    time.sleep(0.5)
    assert f3.ok("TIME_LEFT")[6] == "fay3"              # không ai trả hộ fay2 nữa
    f2.ok("LEAVE_ROOM")
    passed("sang phòng khác thì auto-bid ở phòng cũ bị hủy, không trả hộ nữa")

    section("v1.2.1: chống lạm dụng")
    for i in range(2):                                  # fay2 đã có "Phong khac", thêm 2 phòng nữa
        f2.ok(f"CREATE_ROOM|Phong spam {i}")
        f2.ok("LEAVE_ROOM")
    f2.err("CREATE_ROOM|Phong spam 2", "E_LIMIT")        # đã có 3 phòng chưa kết thúc
    spam = [r for r in f2.req("LIST_ROOMS")[1:-1] if r[2] == "Phong spam 1"]
    f2.ok(f"CLOSE_ROOM|{spam[0][1]}")                   # kết thúc một phòng thì tạo lại được
    f2.ok("CREATE_ROOM|Phong spam 2")
    f2.ok("LEAVE_ROOM")
    passed("mỗi người tối đa 3 phòng chưa kết thúc: phòng thứ 4 bị E_LIMIT, CLOSE_ROOM giải phóng")

    for _ in range(4):
        f2.err("LOGIN|fay1|sai", "E_CREDENTIAL")
    f2.err("LOGIN|fay1|sai", "E_CREDENTIAL")            # lần sai thứ 5: khóa 30 giây
    f2.err("LOGIN|fay1|pw", "E_RATE_LIMIT")             # đúng mật khẩu cũng phải chờ
    passed("sai mật khẩu 5 lần liên tiếp thì tài khoản bị khóa đăng nhập 30 giây")

    for _ in range(5):
        f2.err("LOGIN|nobody|x", "E_CREDENTIAL")
    assert f2.closed_within(2), "connection with 10 failed logins must be closed"
    passed("một kết nối sai 10 lần thì bị đóng")

    g = Conn(P, "flood")
    for _ in range(260):
        g.send("LIST_ROOMS")
    limited = 0
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        f = g._line(0.5)
        if f is None:
            break
        if f[:2] == ["ERR", "E_RATE_LIMIT"]:
            limited += 1
    assert limited >= 20, limited
    passed(f"dồn 260 request một lúc: {limited} request bị E_RATE_LIMIT")

    h = Conn(P, "reg")
    got = None
    for i in range(25):
        r = h.req(f"REGISTER|bulk{i:02d}|pw")[0]
        if r[0] == "ERR":
            got = r
            break
    assert got is not None and got[1] == "E_RATE_LIMIT", got
    passed(f"một IP tạo tối đa 20 tài khoản mỗi giờ (bị chặn sau {i} tài khoản của phần này)")

    code = subprocess.run([server.binary, str(server.port + 1), server.data],
                          stderr=subprocess.PIPE, timeout=5).returncode
    assert code == 1, code
    passed("server thứ hai trên cùng thư mục dữ liệu thoát với mã 1 (server.lock)")

    section("v1.2.1: chủ phòng kết thúc phòng (CLOSE_ROOM)")
    drain(f1, f3)
    f3.ok("LEAVE_ROOM")
    f1.err("CLOSE_ROOM|abc", "E_INVALID")
    f1.err("CLOSE_ROOM|99999", "E_NOT_FOUND")
    f3.err(f"CLOSE_ROOM|{room}", "E_PERMISSION")
    f3.ok(f"JOIN_ROOM|{room}|0")
    drain(f1, f3)
    # Phòng đang đấu: món của fay3 (dẫn 160000) bị chốt bán ngay, món còn chờ thành UNSOLD
    assert f1.req(f"CLOSE_ROOM|{room}")[0] == ["OK_ROOM_CLOSED", str(room)]
    sold = f3.event("EVT_ITEM_SOLD")
    assert sold[3:] == [str(item), "160000", "fay3", "AUCTION"], sold
    f3.event("EVT_AUCTION_END")
    assert not any(e[0] == "EVT_ITEM_START" for e in f3.events), f3.events
    f1.err(f"CLOSE_ROOM|{room}", "E_ROOM_STATE")
    f3.err(f"BID|{item}|200000", "E_ROOM_STATE")
    res = f3.req(f"ROOM_RESULT|{room}")
    assert [r[3:6] for r in res[1:-1]] == [["SOLD", "160000", "fay3"]], res
    passed("phòng đang đấu: OK_ROOM_CLOSED, món đang đấu bán cho người dẫn, EVT_AUCTION_END")

    f3.ok("LEAVE_ROOM")
    f1.ok("LEAVE_ROOM")
    w = int(f1.ok("CREATE_ROOM|Phong cho")[1])
    f1.ok(f"ADD_ITEM|{w}|Mon 1|x|100000|0|60")
    f1.ok(f"ADD_ITEM|{w}|Mon 2|x|100000|0|60")
    f3.ok(f"JOIN_ROOM|{w}|0")
    f1.ok("LEAVE_ROOM")                                 # chủ phòng không cần ở trong phòng
    drain(f1, f3)
    f1.ok(f"CLOSE_ROOM|{w}")
    f3.event("EVT_AUCTION_END")
    rows = f1.req(f"LIST_ITEMS|{w}")
    assert all(r[0] == "ITEM" and "UNSOLD" in r for r in rows[1:-1]), rows
    f3.err(f"JOIN_ROOM|{w}|0", "E_IN_ROOM")
    f1.err(f"START_AUCTION|{w}", "E_ROOM_STATE")
    f3.ok("LEAVE_ROOM")
    f3.err(f"JOIN_ROOM|{w}|0", "E_ROOM_STATE")
    passed("phòng đang chờ: chủ phòng ở ngoài vẫn kết thúc được, mọi món thành UNSOLD")

    if slow:
        section("v1.2.1: 1 giây ân hạn sau khi đồng hồ về 0 (--slow), khoảng 65 giây")
        g1 = int(f1.ok("CREATE_ROOM|Phong an han")[1])
        gi = int(f1.ok(f"ADD_ITEM|{g1}|Dong ho cat|x|100000|0|60")[1])
        f1.ok(f"ADD_ITEM|{g1}|Mon sau|x|100000|0|60")       # phòng còn món sau: lỗi là E_ITEM_CLOSED
        late = Conn(P, "late")
        late.ok("LOGIN|fay2|pw")
        for conn in (f3, late):
            conn.ok(f"JOIN_ROOM|{g1}|0")
        f1.ok(f"START_AUCTION|{g1}")
        drain(f1, f3, late)
        time.sleep(int(f3.ok("TIME_LEFT")[4]) / 1000 + 0.4)   # đồng hồ đã về 0 được 0,4 giây
        assert f3.ok("TIME_LEFT")[3:5] == ["0", "0"]
        r = f3.req(f"BID|{gi}|110000")[0]
        assert r[0] == "OK_BID", r                           # vẫn trong 1 giây ân hạn
        assert f1.event("EVT_TIME_EXTENDED")[4] in ("29", "30")
        drain(f1, f3, late)
        time.sleep(int(late.ok("TIME_LEFT")[4]) / 1000 + 1.3)  # quá 0 thêm 1,3 giây
        late.err(f"BID|{gi}|120000", "E_ITEM_CLOSED")
        sold = f1.event("EVT_ITEM_SOLD", timeout=3)
        assert sold[3:] == [str(gi), "110000", "fay3", "AUCTION"], sold
        passed("lượt giá tới 0,4 giây sau khi đồng hồ về 0 vẫn được nhận và gia hạn; quá 1 giây thì chốt")
        f1.ok(f"CLOSE_ROOM|{g1}")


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
