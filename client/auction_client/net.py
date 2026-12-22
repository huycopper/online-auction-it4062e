"""Luồng mạng của client: socket chuẩn của Python trong một QThread (README mục 2).

Chỉ luồng này đọc và ghi socket, nên request, ACK và PING không bao giờ chen vào nhau.
Luồng GUI gửi request qua request(), nhận kết quả qua Signal.

v1.1 (PROTOCOL.md mục 5, 8, 11):
- event của phòng có <ev_seq>: áp dụng đúng một lần theo thứ tự, gửi ACK cộng dồn;
- PING khi đã 10 giây chưa gửi gì, đo RTT để chỉnh đồng hồ đếm ngược;
- mất kết nối thì tự kết nối lại, nhớ room và last_seq để vào lại phòng được gửi bù.
"""

from __future__ import annotations

import queue
import socket
import threading
import time

from PySide6.QtCore import QThread, Signal

from . import protocol

IDLE_POLL = 0.02         # giây: luồng mạng thức dậy mỗi 20 ms để nhận request mới từ GUI
PING_INTERVAL = 10       # giây, khi ở sảnh
PING_IN_ROOM = 5         # giây, khi đang ở trong phòng: RTT mới thì cảnh báo mạng trễ mới đúng
RESPONSE_TIMEOUT = 10    # không có response trong ngần này thì coi kết nối đã chết
STALL_WARN = 3.0         # request treo quá ngần này thì báo "server chưa phản hồi" (một lần)
RECONNECT_DELAY = 2


class NetThread(QThread):
    connected = Signal()              # mỗi lần kết nối được (cả lần đầu và kết nối lại)
    disconnected = Signal(str)        # lý do
    response = Signal(int, list)      # req_id, các dòng response (list[list[str]])
    event = Signal(list)              # một event đã được áp dụng
    rtt_changed = Signal(float)       # giây
    stalled = Signal(float)           # một request đã chờ response quá STALL_WARN giây
    link_issue = Signal(str)          # "duplicate" hoặc "gap": server đang gửi lại event (mất gói)

    def __init__(self, host: str, port: int) -> None:
        super().__init__()
        self.host, self.port = host, port
        self._outbox: queue.Queue[tuple[int, list[str]]] = queue.Queue()
        self._id_lock = threading.Lock()
        self._next_id = 1
        self._stopping = threading.Event()
        # Trạng thái v1.1. Chỉ luồng mạng ghi; luồng GUI chỉ đọc.
        self.epoch: str | None = None
        self.room_id = 0
        self.last_seq = 0
        self.rtt = 0.0
        self.samples: dict[int, float] = {}   # req_id -> RTT đo ở luồng mạng (từ lúc gửi tới lúc có response)
        # Chỉ để demo (--fake-delay-ms): mỗi request bị giữ lại ngần này giây trước khi gửi, giả
        # làm đường truyền chậm. ACK không bị làm chậm. v1.2.1: không sleep() nữa; request được hẹn
        # giờ gửi, trong lúc chờ luồng mạng vẫn đọc event và gửi ACK như thường.
        self.fake_delay = 0.0
        self._join_last = 0
        self._resume = (0, 0, None)   # (room_id, last_seq, epoch) lúc mất kết nối

    # ---- gọi từ luồng GUI
    def request(self, fields: list[str]) -> int:
        with self._id_lock:
            req_id = self._next_id
            self._next_id += 1
        self._outbox.put((req_id, [str(f) for f in fields]))
        return req_id

    def resume_seq(self, room_id: int) -> int:
        """last_seq dùng cho JOIN_ROOM khi vào lại phòng sau khi mất kết nối, 0 nếu không gửi bù được."""
        room, seq, epoch = self._resume
        return seq if room == room_id and epoch is not None and epoch == self.epoch else 0

    def stop(self) -> None:
        self._stopping.set()
        self.wait(3000)

    # ---- luồng mạng
    def run(self) -> None:
        while not self._stopping.is_set():
            try:
                sock = socket.create_connection((self.host, self.port), timeout=5)
            except OSError as e:
                self.disconnected.emit(f"Không kết nối được tới {self.host}:{self.port} ({e.strerror or e})")
                self._stopping.wait(RECONNECT_DELAY)
                continue
            sock.settimeout(IDLE_POLL)
            self._sock = sock               # chỉ để test cắt kết nối giả lập rớt mạng
            self.connected.emit()
            reason = self._serve(sock)
            sock.close()
            self._resume = (self.room_id, self.last_seq, self.epoch)
            self.room_id = 0
            self._fail_pending()
            if self._stopping.is_set():
                return
            self.disconnected.emit(reason)
            self._stopping.wait(RECONNECT_DELAY)

    def _fail_pending(self) -> None:
        lost = [["ERR", "E_DISCONNECTED", "Connection lost"]]
        for req_id in self._inflight_ids:
            self.response.emit(req_id, lost)
        while True:
            try:
                req_id, _ = self._outbox.get_nowait()
            except queue.Empty:
                return
            self.response.emit(req_id, lost)

    def _serve(self, sock: socket.socket) -> str:
        buf = b""
        inflight: dict | None = None
        last_send = time.monotonic()
        self._inflight_ids: list[int] = []

        delayed: list[str] | None = None     # request đang bị giữ lại bởi --fake-delay-ms
        send_at = 0.0

        def send(fields: list[str]) -> None:
            nonlocal last_send
            sock.sendall(protocol.build(fields))
            last_send = time.monotonic()

        try:
            while not self._stopping.is_set():
                now = time.monotonic()
                # P6: chỉ gửi request kế tiếp khi request trước đã có response
                if inflight is None:
                    item: tuple[int, list[str]] | None = None
                    try:
                        item = self._outbox.get_nowait()
                    except queue.Empty:
                        interval = PING_IN_ROOM if self.room_id else PING_INTERVAL
                        if now - last_send >= interval:
                            item = (0, ["PING"])          # req_id 0: của luồng mạng, không báo GUI
                    if item is not None:
                        req_id, fields = item
                        if fields[0] == "JOIN_ROOM":
                            self._join_last = int(fields[2])
                        sent_at = time.monotonic()        # trước khi gửi: RTT gồm cả độ trễ giả lập
                        if self.fake_delay > 0:
                            delayed, send_at = fields, sent_at + self.fake_delay
                            last_send = sent_at           # PING không bị hẹn chồng lên nhau
                        else:
                            send(fields)
                        inflight = {"id": req_id, "sent": sent_at, "lines": [], "stalled": False}
                        self._inflight_ids = [req_id] if req_id else []
                else:
                    waited = now - inflight["sent"]
                    if waited > RESPONSE_TIMEOUT:
                        return "Server không trả lời"
                    if waited > STALL_WARN and not inflight["stalled"]:
                        inflight["stalled"] = True
                        self.stalled.emit(waited)

                if delayed is not None:
                    if time.monotonic() >= send_at:
                        send(delayed)
                        delayed = None
                        sock.settimeout(IDLE_POLL)
                    else:
                        sock.settimeout(max(0.005, min(IDLE_POLL, send_at - time.monotonic())))
                try:
                    chunk = sock.recv(65536)
                except socket.timeout:
                    chunk = None
                if chunk == b"":
                    return "Server đã đóng kết nối"
                if chunk:
                    buf += chunk

                need_ack = False
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    try:
                        fields = protocol.parse(raw)
                    except ValueError:
                        continue
                    if protocol.is_event(fields):
                        need_ack |= self._on_event(fields)
                    elif inflight is not None:
                        lines = inflight["lines"]
                        lines.append(fields)
                        if lines[0][0] not in protocol.MULTI_LINE or fields[0].startswith("END_"):
                            self._on_response(inflight["id"], inflight["sent"], lines)
                            inflight = None
                            self._inflight_ids = []
                if need_ack and self.room_id:
                    send(["ACK", self.room_id, self.last_seq])
        except OSError as e:
            return f"Lỗi mạng: {e.strerror or e}"
        return "Đã dừng"

    def _on_response(self, req_id: int, sent: float, lines: list[list[str]]) -> None:
        sample = time.monotonic() - sent
        self.rtt = sample if self.rtt == 0 else 0.7 * self.rtt + 0.3 * sample
        self.rtt_changed.emit(self.rtt)
        if req_id:
            self.samples[req_id] = sample
        f = lines[0]
        if f[0] == "OK_LOGIN":
            self.epoch = f[2]
        elif f[0] == "OK_ROOM_CREATED":
            self.room_id, self.last_seq = int(f[1]), 0
        elif f[0] == "OK_JOINED":
            self.room_id = int(f[1])
            self.last_seq = int(f[6]) if f[7] == "0" else self._join_last
        elif f[0] in ("OK_LEFT", "OK_LOGOUT"):
            self.room_id, self.last_seq = 0, 0
        if req_id:
            self.response.emit(req_id, lines)

    def _on_event(self, f: list[str]) -> bool:
        """Áp dụng event nếu đúng lượt. Trả True nếu cần gửi ACK (PROTOCOL.md mục 8)."""
        if f[0] == "EVT_KICKED":
            self.event.emit(f)
            return False
        try:
            seq, room = int(f[1]), int(f[2])
        except (IndexError, ValueError):
            return False
        if seq == 0:                       # ảnh chụp khi vào phòng: áp dụng, không ACK
            self.event.emit(f)
            return False
        if room != self.room_id:
            return False
        if seq == self.last_seq + 1:
            self.last_seq = seq
            self.event.emit(f)
        else:
            # seq <= last_seq: bản trùng do server gửi lại. seq > last_seq + 1: hụt số,
            # server sẽ gửi lại từ last_seq + 1. Cả hai trường hợp chỉ cần ACK lại số cuối,
            # và là dấu hiệu mạng đang mất gói (cảnh báo mạng trễ).
            self.link_issue.emit("duplicate" if seq <= self.last_seq else "gap")
        return True
