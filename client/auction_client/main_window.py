"""Cửa sổ chính: giữ NetThread, chuyển giữa các màn hình, tự đăng nhập lại khi mất kết nối."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QLabel, QMainWindow, QMessageBox, QStackedWidget

from .lobby_page import LobbyPage
from .login_page import LoginPage
from .models import RoomInfo, error_text, ping_level
from .net import NetThread
from .netmonitor import NetworkMonitor
from .room_page import RoomPage
from .toasts import ToastHost

Callback = Callable[[list[list[str]]], None]


class MainWindow(QMainWindow):
    def __init__(self, host: str, port: int, fake_delay: float = 0.0) -> None:
        super().__init__()
        self.setWindowTitle("Online Auction · nhóm 04")
        self.resize(1180, 760)
        self.username = ""
        self._password = ""                  # chỉ giữ trong RAM để tự đăng nhập lại khi mất kết nối
        self.room: RoomInfo | None = None
        self._callbacks: dict[int, Callback] = {}
        self.last_sample: float | None = None

        self.login_page = LoginPage(self)
        self.lobby_page = LobbyPage(self)
        self.room_page = RoomPage(self)
        self.stack = QStackedWidget()
        for page in (self.login_page, self.lobby_page, self.room_page):
            self.stack.addWidget(page)
        self.setCentralWidget(self.stack)

        self.conn_label = QLabel("Đang kết nối…")
        self.user_label = QLabel()
        self.ping_label = QLabel()
        self.statusBar().addWidget(self.conn_label, 1)
        self.statusBar().addPermanentWidget(self.user_label)
        self.statusBar().addPermanentWidget(self.ping_label)

        # Cảnh báo mạng trễ: monitor quyết định, toast hiển thị (không modal)
        self.toasts = ToastHost(self)
        self.monitor = NetworkMonitor(self.toasts_notify)
        QShortcut(QKeySequence("F5"), self, activated=self._refresh_time_shortcut)

        # Signal từ luồng mạng được Qt đưa sang luồng GUI theo đúng thứ tự phát
        self.net = NetThread(host, port)
        self.net.fake_delay = fake_delay
        self.net.connected.connect(self._on_connected)
        self.net.disconnected.connect(self._on_disconnected)
        self.net.response.connect(self._on_response)
        self.net.event.connect(self._on_event)
        self.net.rtt_changed.connect(self._on_rtt)
        self.net.stalled.connect(self.monitor.on_stalled)
        self.net.link_issue.connect(self.monitor.on_link_issue)
        self.net.start()

    def toasts_notify(self, key: str, level: str, title: str, text: str, sticky: bool) -> None:
        self.toasts.show_toast(key, level, title, text, sticky=sticky)

    def resizeEvent(self, event) -> None:         # noqa: N802 (tên hàm của Qt)
        super().resizeEvent(event)
        self.toasts.relayout()

    def _refresh_time_shortcut(self) -> None:
        if self.stack.currentWidget() is self.room_page:
            self.room_page.refresh_time()

    # ---- gửi request
    def send(self, fields: list[object], callback: Callback | None = None) -> None:
        req_id = self.net.request([str(f) for f in fields])
        if callback is not None:
            self._callbacks[req_id] = callback

    def _on_response(self, req_id: int, lines: list[list[str]]) -> None:
        self.last_sample = self.net.samples.pop(req_id, None)   # RTT thật của request này, đo ở luồng mạng
        callback = self._callbacks.pop(req_id, None)
        if callback is not None:
            callback(lines)

    def _on_event(self, fields: list[str]) -> None:
        if fields[0] == "EVT_KICKED":
            self._kicked(fields[1])
        else:
            self.room_page.handle_event(fields)

    # ---- chuyển màn hình
    def logged_in(self, username: str, password: str) -> None:
        self.username, self._password = username, password
        self.user_label.setText(f"Đăng nhập: {username}")
        self.show_lobby()

    def show_login(self) -> None:
        self.username, self._password, self.room = "", "", None
        self.user_label.clear()
        self.login_page.reset()
        self.stack.setCurrentWidget(self.login_page)

    def show_lobby(self) -> None:
        self.room = None
        self.stack.setCurrentWidget(self.lobby_page)
        self.lobby_page.refresh()

    def enter_room(self, room: RoomInfo) -> None:
        self.room = room
        self.room_page.enter(room)
        self.stack.setCurrentWidget(self.room_page)

    def join_room(self, room_id: int) -> None:
        def done(lines: list[list[str]]) -> None:
            f = lines[0]
            if f[0] != "OK_JOINED":
                QMessageBox.warning(self, "Vào phòng", error_text(f))
                return
            self.enter_room(RoomInfo(int(f[1]), f[2], f[3], f[4], int(f[5])))

        self.send(["JOIN_ROOM", room_id, 0], done)

    # ---- kết nối
    def _on_connected(self) -> None:
        self.conn_label.setText(f"Đã kết nối {self.net.host}:{self.net.port}")
        self.stack.setEnabled(True)
        self.monitor.on_connected()
        if self.username:
            self._relogin()

    def _on_disconnected(self, reason: str) -> None:
        self.conn_label.setText(f"{reason}. Đang thử kết nối lại…")
        self.stack.setEnabled(False)
        self.monitor.on_disconnected(reason)
        if self.room is not None:
            self.room_page.note("Mất kết nối. Đang thử kết nối lại…")

    def _on_rtt(self, rtt: float) -> None:
        # v1.2.1: huy hiệu xanh / vàng / đỏ theo ping (dưới 300 ms, dưới 1 giây, từ 1 giây trở lên)
        level, bg = ping_level(rtt)
        self.ping_label.setStyleSheet(f"background: {bg}; color: white; font-weight: 600; "
                                      "border-radius: 9px; padding: 1px 10px;")
        self.ping_label.setText(f"● Ping {rtt * 1000:.0f} ms")
        self.ping_label.setToolTip({"good": "Mạng tốt", "fair": "Mạng hơi chậm",
                                    "poor": "Mạng chậm"}[level])
        self.room_page.rtt = rtt
        self.monitor.on_rtt(rtt)

    def _relogin(self) -> None:
        """Kết nối lại xong: đăng nhập lại, rồi vào lại phòng cũ để được gửi bù (PROTOCOL.md mục 11)."""
        def after_login(lines: list[list[str]]) -> None:
            if lines[0][0] != "OK_LOGIN":
                self.show_login()
                self.login_page.show_message("Không đăng nhập lại được: " + error_text(lines[0]))
                return
            if self.room is None:
                self.lobby_page.refresh()
                return
            last = self.net.resume_seq(self.room.room_id)
            self.send(["JOIN_ROOM", self.room.room_id, last], self.room_page.on_rejoined)

        self.send(["LOGIN", self.username, self._password], after_login)

    def _kicked(self, reason: str) -> None:
        if reason == "logged in elsewhere":
            self.show_login()               # không tự đăng nhập lại, nếu không hai máy sẽ đá nhau mãi
            QMessageBox.warning(self, "Bị ngắt kết nối", "Tài khoản của bạn vừa đăng nhập ở nơi khác.")
        else:
            QMessageBox.warning(self, "Bị ngắt kết nối", "Server đã tắt. Client sẽ tự kết nối lại khi server bật.")

    def closeEvent(self, event) -> None:      # noqa: N802 (tên hàm của Qt)
        self.net.stop()
        super().closeEvent(event)
