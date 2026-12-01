"""Phòng đấu giá: món đang đấu, đồng hồ đếm ngược, trả giá, hàng đợi (PROTOCOL.md mục 5–8)."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QMessageBox, QPushButton, QSpinBox, QVBoxLayout, QWidget)

from .lobby_page import STATUS_VI
from .models import ItemOnFloor, RoomInfo, deadline_from, error_text, money
from .widgets import fill_table, make_table, row_data, table_dialog

if TYPE_CHECKING:
    from .main_window import MainWindow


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

        # ---- đầu trang
        self.title = QLabel()
        self.title.setStyleSheet("font-size: 20px; font-weight: 600;")
        self.info = QLabel()
        self.info.setStyleSheet("color: #5b6675;")
        result_btn = QPushButton("Kết quả phòng")
        result_btn.clicked.connect(self._room_result)
        leave_btn = QPushButton("Rời phòng")
        leave_btn.clicked.connect(self._leave)
        top = QHBoxLayout()
        heading = QVBoxLayout()
        heading.addWidget(self.title)
        heading.addWidget(self.info)
        top.addLayout(heading, 1)
        top.addWidget(result_btn)
        top.addWidget(leave_btn)

        # ---- món đang đấu
        self.item_name = QLabel()
        self.item_name.setStyleSheet("font-size: 18px; font-weight: 600;")
        self.item_desc = QLabel()
        self.item_desc.setWordWrap(True)
        self.price = QLabel()
        self.price.setStyleSheet("font-size: 22px; font-weight: 700; color: #b45309;")
        self.leader = QLabel()
        self.start_price = QLabel()
        self.buynow_price = QLabel()
        self.countdown = QLabel()
        self.countdown.setStyleSheet("font-size: 34px; font-weight: 700;")
        self.net_warning = QLabel()
        self.net_warning.setStyleSheet("color: #b42318;")
        grid = QGridLayout()
        grid.addWidget(QLabel("Giá hiện tại"), 0, 0)
        grid.addWidget(self.price, 0, 1)
        grid.addWidget(QLabel("Còn lại"), 0, 2)
        grid.addWidget(self.countdown, 0, 3)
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
        self.hint.setStyleSheet("color: #5b6675;")

        item_box = QGroupBox("Vật phẩm đang đấu")
        item_layout = QVBoxLayout(item_box)
        item_layout.addWidget(self.item_name)
        item_layout.addWidget(self.item_desc)
        item_layout.addLayout(grid)
        item_layout.addWidget(self.net_warning)
        item_layout.addLayout(bid_row)
        item_layout.addWidget(self.hint)

        self.log = QListWidget()
        self.log.setWordWrap(True)
        left = QVBoxLayout()
        left.addWidget(item_box)
        left.addWidget(QLabel("Diễn biến"))
        left.addWidget(self.log, 1)

        # ---- hàng đợi và phần của chủ phòng
        self.items_table = make_table(["ID", "Vật phẩm", "Trạng thái", "Giá", "Người dẫn / thắng"])
        refresh_btn = QPushButton("Làm mới hàng đợi")
        refresh_btn.clicked.connect(self.refresh_items)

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

        right = QVBoxLayout()
        right.addWidget(QLabel("Hàng đợi vật phẩm"))
        right.addWidget(self.items_table, 1)
        right.addWidget(refresh_btn)
        right.addWidget(self.owner_box)

        body = QHBoxLayout()
        body.addLayout(left, 3)
        body.addLayout(right, 2)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addLayout(body, 1)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(200)

    # ---- vào phòng
    def enter(self, room: RoomInfo) -> None:
        self.room = room
        self.item = None
        self.log.clear()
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
        else:
            self.item = None
            self.note("Đã vào lại phòng, nhận trạng thái hiện tại.")
        self._refresh_view()
        self.refresh_items()

    def note(self, text: str) -> None:
        self.log.insertItem(0, f"{time.strftime('%H:%M:%S')}  {text}")

    # ---- event của phòng
    def handle_event(self, f: list[str]) -> None:
        if self.room is None:
            return
        kind, me = f[0], self.win.username
        if kind == "EVT_ITEM_START":
            self.item = ItemOnFloor(int(f[2]), int(f[3]), f[4], f[5], int(f[6]), int(f[7]), int(f[8]),
                                    None if f[9] == "-" else f[9], deadline_from(int(f[10]), self.rtt))
            self.room.status = "RUNNING"
            if f[1] == "0":
                self.note(f"Món đang đấu: «{f[4]}», giá hiện tại {money(int(f[8]))}.")
            else:
                self.note(f"Món «{f[4]}» lên sàn, khởi điểm {money(int(f[6]))}, {f[10]} giây.")
            self.amount.setText(str(self.item.min_bid()))
            self.refresh_items()
        elif kind == "EVT_NEW_BID" and self.item and self.item.item_id == int(f[3]):
            self.item.current_price, self.item.leader = int(f[4]), f[5]
            self.item.deadline = deadline_from(int(f[6]), self.rtt)
            who = "Bạn" if f[5] == me else f[5]
            self.note(f"{who} trả {money(int(f[4]))}.")
            self._update_item_row(int(f[3]), int(f[4]), f[5])
            if not self.amount.hasFocus():
                self.amount.setText(str(self.item.min_bid()))
        elif kind == "EVT_TIME_WARNING" and self.item:
            self.item.deadline = deadline_from(int(f[4]), self.rtt)
            self.note("Còn 30 giây! Trả giá lúc này sẽ được gia hạn thêm 30 giây.")
        elif kind == "EVT_TIME_EXTENDED" and self.item:
            self.item.deadline = deadline_from(int(f[4]), self.rtt)
            self.note("Gia hạn: đồng hồ quay về 30 giây.")
        elif kind == "EVT_ITEM_SOLD":
            how = "mua ngay" if f[6] == "BUYNOW" else "đấu giá"
            who = "Bạn" if f[5] == me else f[5]
            name = self.item.name if self.item else f"#{f[3]}"
            self.note(f"Đã bán «{name}» cho {who} với giá {money(int(f[4]))} ({how}).")
            self.item = None
            self.refresh_items()
        elif kind == "EVT_ITEM_UNSOLD":
            self.note("Hết giờ, không ai trả giá. Món không bán được.")
            self.item = None
            self.refresh_items()
        elif kind == "EVT_AUCTION_END":
            self.room.status = "FINISHED"
            self.item = None
            self.note("Phiên đấu giá đã kết thúc. Bấm «Kết quả phòng» để xem.")
        elif kind in ("EVT_USER_JOINED", "EVT_USER_LEFT"):
            self.room.member_count = int(f[4])
            if f[3] != me:
                self.note(f"{f[3]} {'đã vào' if kind == 'EVT_USER_JOINED' else 'đã rời'} phòng.")
        self._refresh_view()

    # ---- vẽ lại
    def _refresh_view(self) -> None:
        room, item = self.room, self.item
        if room is None:
            return
        is_owner = room.owner == self.win.username
        self.title.setText(f"Phòng #{room.room_id}: {room.name}")
        self.info.setText(f"Chủ phòng {room.owner}{' (bạn)' if is_owner else ''} · "
                          f"{STATUS_VI.get(room.status, room.status)} · {room.member_count} người trong phòng")
        self.owner_box.setVisible(is_owner and room.status == "WAITING")
        if item is None:
            self.item_name.setText("Chưa có món nào trên sàn" if room.status != "FINISHED"
                                   else "Phiên đấu giá đã kết thúc")
            for label in (self.item_desc, self.price, self.leader, self.start_price, self.buynow_price,
                          self.countdown, self.net_warning):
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
        if is_owner and item is not None:
            self.hint.setText("Chủ phòng không được trả giá trong phòng của mình.")
        elif item is not None:
            self.hint.setText(f"Giá tối thiểu: {money(item.min_bid())} (giá hiện tại + 10.000 đ)")
        else:
            self.hint.clear()
        self._tick()

    def _tick(self) -> None:
        """Đồng hồ đếm ngược theo time.monotonic(), đã bù nửa RTT (DATA_MODEL.md mục 10)."""
        item = self.item
        if item is None:
            return
        left = item.seconds_left()
        if left <= 0:
            self.countdown.setText("Đang chốt…")       # server mới là bên quyết định
            self.countdown.setStyleSheet("font-size: 34px; font-weight: 700; color: #5b6675;")
        else:
            color = "#b42318" if left <= 30 else "#1b2430"
            self.countdown.setText(f"{item.shown_seconds()} giây")
            self.countdown.setStyleSheet(f"font-size: 34px; font-weight: 700; color: {color};")
        late = 0 < left < self.rtt / 2 + 0.3
        self.net_warning.setText("Mạng chậm: lượt trả giá bây giờ có thể tới server khi đã hết giờ."
                                 if late else "")

    # ---- thao tác của người dùng
    def _bid(self) -> None:
        if self.item is None:
            return
        value = digits(self.amount.text())
        if value is None:
            QMessageBox.information(self, "Trả giá", "Nhập số tiền muốn trả.")
            return
        self.win.send(["BID", self.item.item_id, value], self._after_bid)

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
        elif lines[0][0] == "OK_BUY_NOW":
            self.note(f"Bạn đã mua ngay với giá {money(int(lines[0][2]))}.")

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

    def _leave(self) -> None:
        self.win.send(["LEAVE_ROOM"], lambda lines: self.win.show_lobby())
