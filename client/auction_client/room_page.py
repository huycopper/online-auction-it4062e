"""Phòng đấu giá: món đang đấu, đồng hồ đếm ngược, trả giá, auto-bid, chat, hàng đợi
(PROTOCOL.md mục 5–8, 10)."""

from __future__ import annotations

import html
import math
import time
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtWidgets import (QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QMessageBox, QPushButton, QSpinBox, QSplitter,
                               QTextBrowser, QVBoxLayout, QWidget)

from . import theme
from .lobby_page import STATUS_VI
from .models import (MAX_CHAT_BYTES, MIN_INCREMENT, ItemOnFloor, RoomInfo, deadline_from, error_text,
                     money, ping_level)
from .widgets import fill_table, make_table, row_data, table_dialog

if TYPE_CHECKING:
    from .main_window import MainWindow

REFRESH_TEXT = "⟳ Làm mới thời gian"
CLOCK_STYLE = "font-size: 34px; font-weight: 700; color: {color};"
LAG_NOTICE_WINDOW = 30          # giây cuối của món đang đấu thì hiện toast ước lượng độ trễ
LAG_NOTICE_KEY = "bidlag"
PRICE_STYLE = "font-size: 22px; font-weight: 700; color: {color};"


def digits(text: str) -> int | None:
    """'850.000' hoặc '850 000' → 850000. Hiển thị có dấu chấm, gửi đi là số trơn."""
    only = "".join(ch for ch in text if ch.isdigit())
    return int(only) if only else None


class RoomPage(QWidget):
    def __init__(self, win: MainWindow) -> None:
        super().__init__()
        self.win = win
        self.room: RoomInfo | None = None
        self.item: ItemOnFloor | None = None
        self.rtt = 0.0
        self.auto_max: int | None = None      # trần auto-bid của mình cho món đang đấu
        self._auto_stopped = False            # auto-bid vừa bị vượt trần: hiện cảnh báo đỏ
        self._last_manual = 0                 # giá của lượt trả tay gần nhất, để phân biệt với auto-bid
        self._time_pending = False            # đang chờ OK_TIME_LEFT của nút Làm mới
        self._sync_pending = False            # v1.2.1: đang chờ OK_TIME_LEFT tự hỏi (_sync_time)
        self._lag_notice_shown = False        # toast "mạng trong 30 giây cuối" đang hiện
        self._fill_min = False                # v1.2.1: điền giá tối thiểu khi OK_TIME_LEFT về

        # ---- đầu trang
        self.title = QLabel()
        self.title.setStyleSheet("font-size: 20px; font-weight: 600;")
        self.info = QLabel()
        result_btn = QPushButton("Kết quả phòng")
        result_btn.clicked.connect(self._room_result)
        self.close_btn = QPushButton("Kết thúc phòng")    # v1.2.1: chỉ chủ phòng thấy
        self.close_btn.setToolTip("Dừng phiên: món đang đấu bán cho người đang dẫn giá (nếu có), "
                                  "các món còn chờ không bán")
        self.close_btn.clicked.connect(self._close_room)
        leave_btn = QPushButton("Rời phòng")
        leave_btn.clicked.connect(self._leave)
        top = QHBoxLayout()
        heading = QVBoxLayout()
        heading.addWidget(self.title)
        heading.addWidget(self.info)
        top.addLayout(heading, 1)
        top.addWidget(self.close_btn)
        top.addWidget(result_btn)
        top.addWidget(leave_btn)

        # ---- món đang đấu
        self.item_name = QLabel()
        self.item_name.setStyleSheet("font-size: 18px; font-weight: 600;")
        self.item_desc = QLabel()
        self.item_desc.setWordWrap(True)
        self.price = QLabel()
        self.leader = QLabel()
        self.start_price = QLabel()
        self.buynow_price = QLabel()
        self.countdown = QLabel()
        self.refresh_btn = QPushButton(REFRESH_TEXT)
        self.refresh_btn.setToolTip("Hỏi server số giây còn lại (F5)")
        self.refresh_btn.clicked.connect(self.refresh_time)
        self.server_time = QLabel()
        self.server_time.setWordWrap(True)
        clock_box = QVBoxLayout()
        clock_row = QHBoxLayout()
        clock_row.addWidget(self.countdown)
        clock_row.addWidget(self.refresh_btn)
        clock_row.addStretch(1)
        clock_box.addLayout(clock_row)
        clock_box.addWidget(self.server_time)

        grid = QGridLayout()
        grid.addWidget(QLabel("Giá hiện tại"), 0, 0)
        grid.addWidget(self.price, 0, 1)
        grid.addWidget(QLabel("Còn lại"), 0, 2)
        grid.addLayout(clock_box, 0, 3)
        grid.addWidget(QLabel("Người dẫn"), 1, 0)
        grid.addWidget(self.leader, 1, 1)
        grid.addWidget(QLabel("Khởi điểm"), 2, 0)
        grid.addWidget(self.start_price, 2, 1)
        grid.addWidget(QLabel("Mua ngay"), 2, 2)
        grid.addWidget(self.buynow_price, 2, 3)

        self.amount = QLineEdit()
        self.amount.setPlaceholderText("Số tiền, ví dụ 510000")
        self.amount.returnPressed.connect(self._bid)
        self.bid_btn = QPushButton("Trả giá")
        self.bid_btn.clicked.connect(self._bid)
        self.buy_btn = QPushButton("Mua ngay")
        self.buy_btn.clicked.connect(self._buy_now)
        bid_row = QHBoxLayout()
        bid_row.addWidget(self.amount, 1)
        bid_row.addWidget(self.bid_btn)
        bid_row.addWidget(self.buy_btn)
        self.hint = QLabel()

        # ---- auto-bid
        self.auto_input = QLineEdit()
        self.auto_input.setPlaceholderText("Trần tự động, ví dụ 900000")
        self.auto_input.returnPressed.connect(self._auto_set)
        self.auto_btn = QPushButton("Bật tự động")
        self.auto_btn.clicked.connect(self._auto_set)
        self.auto_cancel_btn = QPushButton("Hủy")
        self.auto_cancel_btn.clicked.connect(self._auto_cancel)
        self.auto_label = QLabel()
        self.auto_label.setWordWrap(True)
        auto_row = QHBoxLayout()
        auto_row.addWidget(QLabel("Tự động trả tới tối đa"))
        auto_row.addWidget(self.auto_input, 1)
        auto_row.addWidget(self.auto_btn)
        auto_row.addWidget(self.auto_cancel_btn)

        item_box = QGroupBox("Vật phẩm đang đấu")
        item_layout = QVBoxLayout(item_box)
        item_layout.addWidget(self.item_name)
        item_layout.addWidget(self.item_desc)
        item_layout.addLayout(grid)
        item_layout.addLayout(bid_row)
        item_layout.addWidget(self.hint)
        item_layout.addLayout(auto_row)
        item_layout.addWidget(self.auto_label)

        self.log = QListWidget()
        self.log.setWordWrap(True)
        left = QVBoxLayout()
        left.addWidget(item_box)
        left.addWidget(QLabel("Diễn biến"))
        left.addWidget(self.log, 1)

        # ---- hàng đợi, chat và phần của chủ phòng
        self.items_table = make_table(["ID", "Vật phẩm", "Trạng thái", "Giá", "Người dẫn / thắng"])
        queue_refresh_btn = QPushButton("Làm mới hàng đợi")
        queue_refresh_btn.clicked.connect(self.refresh_items)
        queue_box = QWidget()
        queue_layout = QVBoxLayout(queue_box)
        queue_layout.setContentsMargins(0, 0, 0, 0)
        queue_layout.addWidget(QLabel("Hàng đợi vật phẩm"))
        queue_layout.addWidget(self.items_table, 1)
        queue_layout.addWidget(queue_refresh_btn)

        self.chat = QTextBrowser()
        self.chat.setOpenLinks(False)
        self.chat.setOpenExternalLinks(False)
        self.chat_input = QLineEdit()
        self.chat_input.setPlaceholderText("Nhắn cho mọi người trong phòng…")
        self.chat_input.returnPressed.connect(self._send_chat)
        self.chat_input.textChanged.connect(self._chat_counter)
        self.chat_count = QLabel()
        send_btn = QPushButton("Gửi")
        send_btn.clicked.connect(self._send_chat)
        chat_row = QHBoxLayout()
        chat_row.addWidget(self.chat_input, 1)
        chat_row.addWidget(self.chat_count)
        chat_row.addWidget(send_btn)
        chat_box = QWidget()
        chat_layout = QVBoxLayout(chat_box)
        chat_layout.setContentsMargins(0, 0, 0, 0)
        chat_layout.addWidget(QLabel("Chat trong phòng"))
        chat_layout.addWidget(self.chat, 1)
        chat_layout.addLayout(chat_row)

        self.new_name = QLineEdit()
        self.new_name.setMaxLength(100)
        self.new_desc = QLineEdit()
        self.new_desc.setMaxLength(1000)
        self.new_start = QLineEdit()
        self.new_start.setPlaceholderText("ví dụ 500000")
        self.new_buynow = QLineEdit()
        self.new_buynow.setPlaceholderText("0 = không cho mua ngay")
        self.new_duration = QSpinBox()
        self.new_duration.setRange(60, 3600)
        self.new_duration.setValue(120)
        self.new_duration.setSuffix(" giây")
        add_btn = QPushButton("Thêm vào hàng đợi")
        add_btn.clicked.connect(self._add_item)
        del_btn = QPushButton("Xóa món đã chọn")
        del_btn.clicked.connect(self._del_item)
        self.start_btn = QPushButton("Bắt đầu đấu giá")
        self.start_btn.setStyleSheet("font-weight: 600;")
        self.start_btn.clicked.connect(self._start)
        form = QFormLayout()
        form.addRow("Tên", self.new_name)
        form.addRow("Mô tả", self.new_desc)
        form.addRow("Giá khởi điểm", self.new_start)
        form.addRow("Giá mua ngay", self.new_buynow)
        form.addRow("Thời lượng", self.new_duration)
        owner_buttons = QHBoxLayout()
        owner_buttons.addWidget(add_btn)
        owner_buttons.addWidget(del_btn)
        self.owner_box = QGroupBox("Chủ phòng: chuẩn bị hàng đợi")
        owner_layout = QVBoxLayout(self.owner_box)
        owner_layout.addLayout(form)
        owner_layout.addLayout(owner_buttons)
        owner_layout.addWidget(self.start_btn)

        right = QSplitter(Qt.Orientation.Vertical)
        right.addWidget(queue_box)
        right.addWidget(chat_box)
        right.addWidget(self.owner_box)
        right.setStretchFactor(0, 2)
        right.setStretchFactor(1, 3)
        right.setStretchFactor(2, 0)
        right.setChildrenCollapsible(False)

        body = QHBoxLayout()
        body.addLayout(left, 3)
        body.addWidget(right, 2)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addLayout(body, 1)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(200)
        self._apply_theme()

    # ---- vào phòng
    def enter(self, room: RoomInfo) -> None:
        self.room = room
        self.item = None
        self._sync_pending = False
        self._fill_min = False
        self._reset_auto()
        self.server_time.clear()
        self.log.clear()
        self.chat.clear()                     # lịch sử chat (EVT_CHAT|0) sẽ tới ngay sau response
        self.amount.clear()
        self.note("Bạn đã vào phòng.")
        self._refresh_view()
        self.refresh_items()

    def on_rejoined(self, lines: list[list[str]]) -> None:
        """Kết quả JOIN_ROOM tự gửi sau khi kết nối lại (PROTOCOL.md mục 11)."""
        f = lines[0]
        if f[0] != "OK_JOINED" or self.room is None:
            QMessageBox.warning(self, "Vào lại phòng", error_text(f))
            self.win.show_lobby()
            return
        self.room.status, self.room.member_count = f[4], int(f[5])
        if f[7] == "1":
            self.note("Đã vào lại phòng. Server gửi bù các sự kiện bạn bị lỡ.")
            if self.item is not None:         # auto-bid có thể đã hết trần lúc vắng mặt
                self._query_auto_status(self.item.item_id)
        else:
            self.item = None
            self._reset_auto()
            self.chat.clear()                 # server gửi lại 20 tin gần nhất
            self.note("Đã vào lại phòng, nhận trạng thái hiện tại.")
        self.server_time.clear()
        self._refresh_view()
        self.refresh_items()

    def note(self, text: str) -> None:
        self.log.insertItem(0, f"{time.strftime('%H:%M:%S')}  {text}")

    # ---- event của phòng
    def handle_event(self, f: list[str]) -> None:
        if self.room is None:
            return
        kind, me = f[0], self.win.username
        if kind == "EVT_CHAT":
            self._add_chat(f[3], int(f[4]), f[5], history=f[1] == "0")
            return
        if kind == "EVT_ITEM_START":
            self.item = ItemOnFloor(int(f[2]), int(f[3]), f[4], f[5], int(f[6]), int(f[7]), int(f[8]),
                                    None if f[9] == "-" else f[9], deadline_from(int(f[10]), self._link_rtt()))
            self.room.status = "RUNNING"
            self.server_time.clear()
            self._reset_auto()
            if f[1] == "0":
                self.note(f"Món đang đấu: «{f[4]}», giá hiện tại {money(int(f[8]))}.")
                self._query_auto_status(self.item.item_id)
            else:
                self.note(f"Món «{f[4]}» lên sàn, khởi điểm {money(int(f[6]))}, {f[10]} giây.")
            self.amount.setText(str(self.item.min_bid()))
            self.refresh_items()
            self._sync_time()
        elif kind == "EVT_NEW_BID" and self.item and self.item.item_id == int(f[3]):
            price, bidder = int(f[4]), f[5]
            self.item.current_price, self.item.leader = price, bidder
            self.item.deadline = deadline_from(int(f[6]), self._link_rtt())
            who = "Bạn" if bidder == me else bidder
            by_auto = bidder == me and price != self._last_manual and self.auto_max is not None
            self.note(f"{who} trả {money(price)}" + (" (auto-bid trả hộ)." if by_auto else "."))
            if self.auto_max is not None and bidder != me and price + MIN_INCREMENT > self.auto_max:
                # Người khác dẫn mà giá + 10.000 vượt trần: server đã xóa auto-bid của mình
                self.auto_max = None
                self._auto_stopped = True
                self.note("Auto-bid đã dừng: giá đã vượt trần của bạn.")
            self._update_item_row(int(f[3]), price, bidder)
            if not self.amount.hasFocus():
                self.amount.setText(str(self.item.min_bid()))
        elif kind == "EVT_TIME_WARNING" and self.item:
            self.item.deadline = deadline_from(int(f[4]), self._link_rtt())
            self.note("Còn 30 giây! Trả giá lúc này sẽ được gia hạn thêm 30 giây.")
            self._sync_time()
        elif kind == "EVT_TIME_EXTENDED" and self.item:
            self.item.deadline = deadline_from(int(f[4]), self._link_rtt())
            self.note("Gia hạn: đồng hồ quay về 30 giây.")
            self._sync_time()
        elif kind == "EVT_ITEM_SOLD":
            how = "mua ngay" if f[6] == "BUYNOW" else "đấu giá"
            who = "Bạn" if f[5] == me else f[5]
            name = self.item.name if self.item else f"#{f[3]}"
            self.note(f"Đã bán «{name}» cho {who} với giá {money(int(f[4]))} ({how}).")
            self.item = None
            self._reset_auto()
            self.server_time.clear()
            self.refresh_items()
        elif kind == "EVT_ITEM_UNSOLD":
            self.note("Hết giờ, không ai trả giá. Món không bán được.")
            self.item = None
            self._reset_auto()
            self.server_time.clear()
            self.refresh_items()
        elif kind == "EVT_AUCTION_END":
            self.room.status = "FINISHED"
            self.item = None
            self._reset_auto()
            self.note("Phiên đấu giá đã kết thúc. Bấm «Kết quả phòng» để xem.")
        elif kind in ("EVT_USER_JOINED", "EVT_USER_LEFT"):
            self.room.member_count = int(f[4])
            if f[3] != me:
                self.note(f"{f[3]} {'đã vào' if kind == 'EVT_USER_JOINED' else 'đã rời'} phòng.")
        self._refresh_view()

    # ---- độ trễ (v1.2.1)
    def _fake_delay(self) -> float:
        return getattr(self.win.net, "fake_delay", 0.0)

    def _link_rtt(self) -> float:
        """RTT thật của đường truyền. --fake-delay-ms chỉ làm chậm chiều gửi, event không bị chậm."""
        return max(0.0, self.rtt - self._fake_delay())

    def _sync_time(self, fill_min: bool = False) -> None:
        """Hỏi TIME_LEFT lặng lẽ (không đổi nhãn nút) để đồng hồ khớp server tới từng mili giây.
        Gọi khi món lên sàn, khi còn 30 giây, sau mỗi lần gia hạn và sau lượt trả giá bị từ chối:
        đúng lúc từng giây quan trọng. OK_TIME_LEFT có cả giá và người dẫn, nên cập nhật luôn.
        fill_min: điền giá tối thiểu mới vào ô số tiền (sau E_BID_TOO_LOW). Nếu đang có một lượt hỏi
        dở thì chỉ ghi nhớ cờ này, câu trả lời của lượt đó sẽ điền."""
        self._fill_min = self._fill_min or fill_min
        if self.item is None or self._sync_pending:
            return
        self._sync_pending = True
        t0 = time.monotonic()
        item_id = self.item.item_id

        def done(lines: list[list[str]]) -> None:
            self._sync_pending = False
            f = lines[0]
            item = self.item
            if f[0] != "OK_TIME_LEFT" or item is None or item.item_id != int(f[2]) or item_id != item.item_id:
                return
            sample = self.win.last_sample
            rtt = max(0.0, (sample if sample is not None else time.monotonic() - t0) - self._fake_delay())
            item.deadline = time.monotonic() - rtt / 2 + int(f[4]) / 1000
            item.current_price = int(f[5])
            item.leader = None if f[6] == "-" else f[6]
            if self._fill_min:
                self._fill_min = False
                self.amount.setText(str(item.min_bid()))
            self._refresh_view()

        self.win.send(["TIME_LEFT"], done)

    # ---- vẽ lại
    def _is_owner(self) -> bool:
        return self.room is not None and self.room.owner == self.win.username

    def _refresh_view(self) -> None:
        room, item = self.room, self.item
        if room is None:
            return
        is_owner = self._is_owner()
        self.title.setText(f"Phòng #{room.room_id}: {room.name}")
        self.info.setText(f"Chủ phòng {room.owner}{' (bạn)' if is_owner else ''} · "
                          f"{STATUS_VI.get(room.status, room.status)} · {room.member_count} người trong phòng")
        self.owner_box.setVisible(is_owner and room.status == "WAITING")
        self.close_btn.setVisible(is_owner and room.status != "FINISHED")
        if item is None:
            self.item_name.setText("Chưa có món nào trên sàn" if room.status != "FINISHED"
                                   else "Phiên đấu giá đã kết thúc")
            for label in (self.item_desc, self.price, self.leader, self.start_price, self.buynow_price,
                          self.countdown, self.server_time):
                label.clear()
        else:
            self.item_name.setText(f"#{item.item_id} · {item.name}")
            self.item_desc.setText(item.desc or "(không có mô tả)")
            self.price.setText(money(item.current_price))
            self.leader.setText("chưa có ai" if item.leader is None
                                else "Bạn" if item.leader == self.win.username else item.leader)
            self.start_price.setText(money(item.start_price))
            self.buynow_price.setText(money(item.buynow_price) if item.buynow_price else "không có")
        can_bid = item is not None and not is_owner
        self.bid_btn.setEnabled(can_bid)
        self.amount.setEnabled(can_bid)
        self.buy_btn.setEnabled(can_bid and item.buynow_price > item.current_price)
        self.refresh_btn.setEnabled(item is not None and not self._time_pending)
        if is_owner and item is not None:
            self.hint.setText("Chủ phòng không được trả giá trong phòng của mình.")
        elif item is not None:
            self.hint.setText(f"Giá tối thiểu: {money(item.min_bid())} (giá hiện tại + 10.000 đ)")
        else:
            self.hint.clear()
        self._refresh_auto()
        self._tick()

    def _tick(self) -> None:
        """Đồng hồ đếm ngược theo time.monotonic(), đã bù nửa RTT (DATA_MODEL.md mục 10)."""
        item = self.item
        self._update_lag_notice(item)
        if item is None:
            return
        left = item.seconds_left()
        if left <= 0:
            self.countdown.setText("Đang chốt…")       # server mới là bên quyết định
            self.countdown.setStyleSheet(CLOCK_STYLE.format(color=theme.muted()))
        else:
            color = theme.bad() if left <= 30 else theme.text()
            self.countdown.setText(f"{item.shown_seconds()} giây")
            self.countdown.setStyleSheet(CLOCK_STYLE.format(color=color))

    # ---- thông báo mạng trong 30 giây cuối (góc trên phải)
    def _update_lag_notice(self, item: ItemOnFloor | None) -> None:
        """Trong 30 giây cuối của món đang đấu, hiện toast: mạng đang tốt hay trễ, và ước lượng thời
        gian một lệnh trả giá đi tới server rồi nhận lại kết quả (đúng một RTT, gồm cả độ trễ giả
        lập của --fake-delay-ms vì lệnh thật sự bị trễ ngần đó). Hết 30 giây, rời phòng hoặc
        món kết thúc thì toast tự tắt. Chủ phòng không trả giá nên không cần."""
        left = item.seconds_left() if item is not None else 0.0
        active = (item is not None and 0 < left <= LAG_NOTICE_WINDOW and self.rtt > 0
                  and self.win.room is not None and not self._is_owner()
                  and self.win.stack.currentWidget() is self)
        if not active:
            if self._lag_notice_shown:
                self._lag_notice_shown = False
                self.win.toasts.hide_toast(LAG_NOTICE_KEY)
            return
        level, _ = ping_level(self.rtt)
        title = {"good": "Mạng tốt", "fair": "Mạng hơi trễ", "poor": "Mạng đang trễ"}[level]
        ms = self.rtt * 1000
        text = (f"Còn {item.shown_seconds()} giây. Một lệnh trả giá cần khoảng {ms:.0f} ms để "
                f"tới server và nhận lại kết quả.")
        if level != "good":
            text += f" Hãy trả giá sớm hơn ít nhất {math.ceil(self.rtt + 0.5)} giây so với giờ chốt."
        self._lag_notice_shown = True
        self.win.toasts.show_toast(LAG_NOTICE_KEY, {"good": "ok", "fair": "warn", "poor": "error"}[level],
                                   title, text, sticky=True)

    # ---- giao diện sáng/tối
    def _apply_theme(self) -> None:
        for label in (self.info, self.server_time, self.hint):
            label.setStyleSheet(f"color: {theme.muted()};")
        self.chat_count.setStyleSheet(f"color: {theme.accent()};")
        self.price.setStyleSheet(PRICE_STYLE.format(color=theme.accent()))
        self.countdown.setStyleSheet(CLOCK_STYLE.format(color=theme.text()))
        self._refresh_auto()
        if self.item is not None:
            self._tick()

    def changeEvent(self, event) -> None:      # noqa: N802 (tên hàm của Qt)
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "chat_count"):
            self._apply_theme()

    # ---- làm mới thời gian (TIME_LEFT)
    def refresh_time(self) -> None:
        """Hỏi server số giây còn lại và hiện đúng con số đó (slide "Refresh button")."""
        item = self.item
        if item is None or self._time_pending:
            return
        self._time_pending = True
        self.refresh_btn.setEnabled(False)
        self.refresh_btn.setText("Đang hỏi…")
        t0 = time.monotonic()

        def done(lines: list[list[str]]) -> None:
            self._time_pending = False
            self.refresh_btn.setText(REFRESH_TEXT)
            f = lines[0]
            if f[0] != "OK_TIME_LEFT":
                self.server_time.clear()
                self.note(f"Không làm mới được thời gian: {error_text(f)}")
                self._refresh_view()
                return
            sample = self.win.last_sample          # RTT đo ở luồng mạng, không tính thời gian chờ trong hàng đợi
            rtt = sample if sample is not None else time.monotonic() - t0
            link_rtt = max(0.0, rtt - self._fake_delay())
            current = self.item
            server_left = int(f[4]) / 1000
            if current is None or current.item_id != int(f[2]):
                self.note("Trạng thái đã được đồng bộ lại.")
                self.refresh_items()
                self._refresh_view()
                return
            local_before = current.seconds_left()
            current.deadline = time.monotonic() - link_rtt / 2 + server_left
            current.current_price = int(f[5])
            current.leader = None if f[6] == "-" else f[6]
            text = (f"Server: còn {int(f[3])} giây (lúc {time.strftime('%H:%M:%S')}, "
                    f"ping {(self.rtt or rtt) * 1000:.0f} ms)")      # cùng số với huy hiệu Ping ở góc
            if abs(local_before - server_left) >= 0.5:
                text += f" · đồng hồ máy bạn lệch {abs(local_before - server_left):.1f} giây, đã chỉnh"
                self.note(f"Làm mới thời gian: server còn {int(f[3])} giây, "
                          f"đồng hồ máy lệch {abs(local_before - server_left):.1f} giây, đã chỉnh.")
            self.server_time.setText(text)
            self._refresh_view()

        self.win.send(["TIME_LEFT"], done)

    # ---- thao tác của người dùng
    def _bid(self) -> None:
        if self.item is None:
            return
        value = digits(self.amount.text())
        if value is None:
            QMessageBox.information(self, "Trả giá", "Nhập số tiền muốn trả.")
            return
        item = self.item
        # v1.2.1: trả giá từ giá mua ngay trở lên là mua ngay (P3), nên phải hỏi như nút Mua ngay
        if item.buynow_price and value >= item.buynow_price:
            if QMessageBox.question(self, "Trả giá", f"{money(value)} không thấp hơn giá mua ngay. Lượt này "
                                    f"sẽ MUA NGAY «{item.name}» với giá {money(item.buynow_price)}. Tiếp tục?") \
                    != QMessageBox.StandardButton.Yes:
                return
        elif value > 10 * max(item.current_price, MIN_INCREMENT):
            if QMessageBox.question(self, "Trả giá", f"Bạn trả {money(value)}, gấp hơn 10 lần giá hiện tại "
                                    f"{money(item.current_price)}. Có gõ thừa số 0 không? Vẫn trả?") \
                    != QMessageBox.StandardButton.Yes:
                return
        self.win.send(["BID", item.item_id, value], self._after_bid)

    def _buy_now(self) -> None:
        if self.item is None:
            return
        price = money(self.item.buynow_price)
        if QMessageBox.question(self, "Mua ngay", f"Mua ngay «{self.item.name}» với giá {price}?") \
                != QMessageBox.StandardButton.Yes:
            return
        self.win.send(["BUY_NOW", self.item.item_id], self._after_bid)

    def _after_bid(self, lines: list[list[str]]) -> None:
        if lines[0][0] == "ERR":
            self.note(f"Không thành công: {error_text(lines[0])}")
            code = lines[0][1] if len(lines[0]) > 1 else ""
            if code in ("E_BID_TOO_LOW", "E_ITEM_CLOSED") and self.item is not None:
                # v1.2.1: có người trả trước mình. Server nói giá tối thiểu: hiện ngay, rồi hỏi
                # TIME_LEFT để giá, người dẫn và đồng hồ khớp server mà không phải bấm Làm mới.
                f = lines[0]
                if code == "E_BID_TOO_LOW" and len(f) > 2 and f[2].startswith("Minimum bid is "):
                    tail = f[2][len("Minimum bid is "):]
                    if tail.isdigit():
                        self.item.current_price = max(self.item.current_price, int(tail) - MIN_INCREMENT)
                        self.amount.setText(tail)
                        self._refresh_view()
                self._sync_time(fill_min=code == "E_BID_TOO_LOW")
        elif lines[0][0] == "OK_BID":
            self._last_manual = int(lines[0][2])
        elif lines[0][0] == "OK_BUY_NOW":
            self.note(f"Bạn đã mua ngay với giá {money(int(lines[0][2]))}.")

    # ---- auto-bid
    def _reset_auto(self) -> None:
        self.auto_max = None
        self._auto_stopped = False
        self._last_manual = 0
        self.auto_input.clear()

    def _refresh_auto(self) -> None:
        item = self.item
        can = item is not None and not self._is_owner()
        self.auto_input.setEnabled(can)
        self.auto_btn.setEnabled(can)
        self.auto_cancel_btn.setEnabled(can and self.auto_max is not None)
        self.auto_btn.setText("Cập nhật trần" if self.auto_max is not None else "Bật tự động")
        self.auto_input.setToolTip("Chủ phòng không được trả giá" if self._is_owner() else "")
        if self.auto_max is not None:
            self.auto_label.setStyleSheet(f"color: {theme.good()};")
            self.auto_label.setText(f"Đang bật: tự động trả hộ tới tối đa {money(self.auto_max)}.")
        elif self._auto_stopped:
            self.auto_label.setStyleSheet(f"color: {theme.bad()};")
            self.auto_label.setText("Auto-bid đã dừng: giá đã vượt trần của bạn.")
        else:
            self.auto_label.clear()

    def _query_auto_status(self, item_id: int) -> None:
        def done(lines: list[list[str]]) -> None:
            f = lines[0]
            if f[0] != "OK_AUTO_BID_STATUS" or self.item is None or self.item.item_id != item_id:
                return
            self.auto_max = int(f[2]) or None
            self._refresh_auto()

        self.win.send(["AUTO_BID_STATUS", item_id], done)

    def _auto_set(self) -> None:
        item = self.item
        if item is None or self._is_owner():
            return
        value = digits(self.auto_input.text())
        if value is None:
            QMessageBox.information(self, "Auto-bid", "Nhập mức trần tự động.")
            return
        if value < item.min_bid():
            QMessageBox.information(self, "Auto-bid", f"Trần phải từ {money(item.min_bid())} trở lên.")
            return
        if item.buynow_price and value >= item.buynow_price:
            QMessageBox.information(self, "Auto-bid", "Muốn trả từ giá mua ngay trở lên thì bấm Mua ngay.")
            return
        item_id = item.item_id

        def done(lines: list[list[str]]) -> None:
            f = lines[0]
            if f[0] != "OK_AUTO_BID":
                self.note(f"Không bật được auto-bid: {error_text(f)}")
                return
            if self.item is not None and self.item.item_id == item_id:
                self.auto_max, self._auto_stopped = int(f[2]), False
                self.note(f"Bật auto-bid, trần {money(self.auto_max)}.")
                self._refresh_auto()

        self.win.send(["AUTO_BID", item_id, value], done)

    def _auto_cancel(self) -> None:
        if self.item is None:
            return

        def done(lines: list[list[str]]) -> None:
            if lines[0][0] in ("OK_AUTO_BID_CANCEL", "ERR"):    # ERR: server đã tự xóa rồi
                self.auto_max, self._auto_stopped = None, False
                self.note("Đã hủy auto-bid.")
                self._refresh_auto()

        self.win.send(["AUTO_BID_CANCEL", self.item.item_id], done)

    # ---- chat
    def _add_chat(self, user: str, ts: int, text: str, history: bool = False) -> None:
        mine = user == self.win.username
        owner = self.room is not None and user == self.room.owner
        when = time.strftime("%H:%M", time.localtime(ts))
        name = html.escape(user) + (" (chủ phòng)" if owner else "")
        color = theme.mine() if mine else theme.text()
        body_color = theme.faint() if history else theme.text()
        body = html.escape(text).replace("\n", "<br>")       # bắt buộc escape: chống chèn HTML
        self.chat.append(f'<span style="color:{theme.faint()}">{when}</span> '
                         f'<b style="color:{color}">{name}</b>: '
                         f'<span style="color:{body_color}">{body}</span>')

    def _chat_system(self, text: str) -> None:
        self.chat.append(f'<i style="color:{theme.accent()}">{html.escape(text)}</i>')

    def _chat_counter(self, text: str) -> None:
        n = len(text.encode("utf-8"))
        self.chat_count.setText(f"{n}/{MAX_CHAT_BYTES}" if n > 400 else "")

    def _send_chat(self) -> None:
        text = self.chat_input.text().strip()
        if not text or self.room is None:
            return
        if len(text.encode("utf-8")) > MAX_CHAT_BYTES:
            self._chat_system(f"Tin nhắn dài quá {MAX_CHAT_BYTES} byte, hãy rút ngắn.")
            return
        self.chat_input.clear()

        def done(lines: list[list[str]]) -> None:
            if lines[0][0] == "OK_CHAT":
                return                                       # tin hiện ra khi EVT_CHAT tới
            self._chat_system(error_text(lines[0]))
            if not self.chat_input.text():
                self.chat_input.setText(text)                # trả lại nội dung để khỏi gõ lại

        self.win.send(["CHAT", text], done)

    # ---- hàng đợi, chủ phòng
    def refresh_items(self) -> None:
        if self.room is not None:
            self.win.send(["LIST_ITEMS", self.room.room_id], self._fill_items)

    def _fill_items(self, lines: list[list[str]]) -> None:
        if lines[0][0] != "OK_ITEMS":
            return
        rows = lines[1:-1]
        fill_table(self.items_table,
                   [[f[1], f[2], STATUS_VI.get(f[4], f[4]), money(int(f[8])), "" if f[9] == "-" else f[9]]
                    for f in rows],
                   [int(f[1]) for f in rows])

    def _update_item_row(self, item_id: int, price: int, leader: str) -> None:
        """Cập nhật giá trong bảng hàng đợi ngay khi có EVT_NEW_BID, không cần gửi lại LIST_ITEMS."""
        for r in range(self.items_table.rowCount()):
            cell = self.items_table.item(r, 0)
            if cell is not None and cell.data(256) == item_id:
                self.items_table.item(r, 3).setText(money(price))
                self.items_table.item(r, 4).setText(leader)

    def _add_item(self) -> None:
        if self.room is None:
            return
        name, start = self.new_name.text().strip(), digits(self.new_start.text())
        buynow = digits(self.new_buynow.text()) or 0
        if not name or start is None:
            QMessageBox.information(self, "Thêm vật phẩm", "Nhập tên và giá khởi điểm.")
            return

        def done(lines: list[list[str]]) -> None:
            if lines[0][0] != "OK_ITEM_ADDED":
                QMessageBox.warning(self, "Thêm vật phẩm", error_text(lines[0]))
                return
            for edit in (self.new_name, self.new_desc, self.new_start, self.new_buynow):
                edit.clear()
            self.note(f"Đã thêm «{name}» vào hàng đợi.")
            self.refresh_items()

        self.win.send(["ADD_ITEM", self.room.room_id, name, self.new_desc.text().strip(), start, buynow,
                       self.new_duration.value()], done)

    def _del_item(self) -> None:
        item_id = row_data(self.items_table)
        if self.room is None or item_id is None:
            QMessageBox.information(self, "Xóa vật phẩm", "Chọn một món trong hàng đợi trước.")
            return

        def done(lines: list[list[str]]) -> None:
            if lines[0][0] != "OK_ITEM_DELETED":
                QMessageBox.warning(self, "Xóa vật phẩm", error_text(lines[0]))
            self.refresh_items()

        self.win.send(["DEL_ITEM", self.room.room_id, item_id], done)

    def _start(self) -> None:
        if self.room is None:
            return

        def done(lines: list[list[str]]) -> None:
            if lines[0][0] != "OK_STARTED":
                QMessageBox.warning(self, "Bắt đầu đấu giá", error_text(lines[0]))

        self.win.send(["START_AUCTION", self.room.room_id], done)

    def _room_result(self) -> None:
        if self.room is None:
            return

        def done(lines: list[list[str]]) -> None:
            if lines[0][0] != "OK_ROOM_RESULT":
                QMessageBox.warning(self, "Kết quả phòng", error_text(lines[0]))
                return
            rows = [[f[2], STATUS_VI.get(f[3], f[3]), money(int(f[4])) if f[4] != "0" else "—",
                     "" if f[5] == "-" else f[5], {"AUCTION": "Đấu giá", "BUYNOW": "Mua ngay"}.get(f[6], "")]
                    for f in lines[1:-1]]
            table_dialog(self, "Kết quả phòng", "Các món đã kết thúc của phòng này.",
                         ["Vật phẩm", "Kết quả", "Giá cuối", "Người thắng", "Cách bán"], rows)

        self.win.send(["ROOM_RESULT", self.room.room_id], done)

    def _close_room(self) -> None:
        """v1.2.1: CLOSE_ROOM. Chủ phòng dừng phiên bất cứ lúc nào (thay cho giới hạn số lần gia hạn)."""
        if self.room is None or not self._is_owner():
            return
        item = self.item
        if item is not None and item.leader:
            what = (f"Món đang đấu «{item.name}» sẽ được BÁN NGAY cho {item.leader} với giá "
                    f"{money(item.current_price)}. ")
        elif item is not None:
            what = f"Món đang đấu «{item.name}» chưa ai trả giá, sẽ không bán được. "
        else:
            what = ""
        if QMessageBox.question(self, "Kết thúc phòng", what + "Các món còn trong hàng đợi sẽ không "
                                "được đấu. Phòng chuyển sang «Đã kết thúc». Tiếp tục?") \
                != QMessageBox.StandardButton.Yes:
            return

        def done(lines: list[list[str]]) -> None:
            if lines[0][0] != "OK_ROOM_CLOSED":
                QMessageBox.warning(self, "Kết thúc phòng", error_text(lines[0]))
            else:
                self.note("Bạn đã kết thúc phòng.")

        self.win.send(["CLOSE_ROOM", self.room.room_id], done)

    def _leave(self) -> None:
        if self.auto_max is not None:
            ask = QMessageBox.question(self, "Rời phòng", "Rời phòng sẽ hủy auto-bid của bạn. Tiếp tục?")
            if ask != QMessageBox.StandardButton.Yes:
                return
        self.win.send(["LEAVE_ROOM"], lambda lines: self.win.show_lobby())
