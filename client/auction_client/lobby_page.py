"""Sảnh: danh sách phòng, tạo phòng, tìm vật phẩm, lịch sử (PROTOCOL.md mục 5, 9)."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout,
                               QWidget)

from .models import RoomInfo, error_text, money
from .widgets import fill_table, make_table, row_data, table_dialog

if TYPE_CHECKING:
    from .main_window import MainWindow

STATUS_VI = {"WAITING": "Chờ bắt đầu", "RUNNING": "Đang đấu", "FINISHED": "Đã kết thúc",
             "PENDING": "Chờ lên sàn", "ACTIVE": "Đang đấu", "SOLD": "Đã bán", "UNSOLD": "Không bán được"}


class LobbyPage(QWidget):
    def __init__(self, win: MainWindow) -> None:
        super().__init__()
        self.win = win

        self.title = QLabel("Danh sách phòng")
        self.title.setStyleSheet("font-size: 20px; font-weight: 600;")
        refresh_btn = QPushButton("Làm mới")
        refresh_btn.clicked.connect(self.refresh)
        history_btn = QPushButton("Lịch sử của tôi")
        history_btn.clicked.connect(self._history)
        logout_btn = QPushButton("Đăng xuất")
        logout_btn.clicked.connect(self._logout)
        top = QHBoxLayout()
        top.addWidget(self.title)
        top.addStretch(1)
        top.addWidget(refresh_btn)
        top.addWidget(history_btn)
        top.addWidget(logout_btn)

        self.table = make_table(["ID", "Tên phòng", "Chủ phòng", "Trạng thái", "Số người", "Số món"])
        self.table.doubleClicked.connect(self._join_selected)

        join_btn = QPushButton("Vào phòng đã chọn")
        join_btn.clicked.connect(self._join_selected)
        self.room_name = QLineEdit()
        self.room_name.setPlaceholderText("Tên phòng mới")
        self.room_name.setMaxLength(100)
        create_btn = QPushButton("Tạo phòng")
        create_btn.clicked.connect(self._create)
        self.keyword = QLineEdit()
        self.keyword.setPlaceholderText("Tìm vật phẩm theo tên hoặc mô tả")
        self.keyword.returnPressed.connect(self._search)
        search_btn = QPushButton("Tìm")
        search_btn.clicked.connect(self._search)

        bottom = QHBoxLayout()
        bottom.addWidget(join_btn)
        bottom.addSpacing(24)
        bottom.addWidget(self.room_name, 2)
        bottom.addWidget(create_btn)
        bottom.addSpacing(24)
        bottom.addWidget(self.keyword, 3)
        bottom.addWidget(search_btn)

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(QLabel("Bấm đúp vào một phòng để vào. Phòng đã kết thúc thì xem kết quả trong lịch sử."))
        layout.addWidget(self.table)
        layout.addLayout(bottom)

    def refresh(self) -> None:
        self.title.setText(f"Danh sách phòng · {self.win.username}")
        self.win.send(["LIST_ROOMS"], self._fill)

    def _fill(self, lines: list[list[str]]) -> None:
        if lines[0][0] != "OK_ROOMS":
            return
        rooms = [RoomInfo(int(f[1]), f[2], f[3], f[4], int(f[5]), int(f[6])) for f in lines[1:-1]]
        fill_table(self.table,
                   [[str(r.room_id), r.name, r.owner, STATUS_VI.get(r.status, r.status), str(r.member_count),
                     str(r.item_count)] for r in rooms],
                   [r.room_id for r in rooms])

    def _join_selected(self) -> None:
        room_id = row_data(self.table)
        if room_id is None:
            QMessageBox.information(self, "Vào phòng", "Chọn một phòng trong danh sách trước.")
            return
        self.win.join_room(int(room_id))

    def _create(self) -> None:
        name = self.room_name.text().strip()
        if not name:
            QMessageBox.information(self, "Tạo phòng", "Nhập tên phòng.")
            return

        def done(lines: list[list[str]]) -> None:
            if lines[0][0] != "OK_ROOM_CREATED":
                QMessageBox.warning(self, "Tạo phòng", error_text(lines[0]))
                return
            self.room_name.clear()
            self.win.enter_room(RoomInfo(int(lines[0][1]), name, self.win.username, "WAITING", 1))

        self.win.send(["CREATE_ROOM", name], done)

    def _search(self) -> None:
        keyword = self.keyword.text().strip()
        if not keyword:
            return

        def done(lines: list[list[str]]) -> None:
            if lines[0][0] != "OK_SEARCH":
                QMessageBox.warning(self, "Tìm kiếm", error_text(lines[0]))
                return
            found = lines[1:-1]
            rows = [[f[2], STATUS_VI.get(f[3], f[3]), f[5], STATUS_VI.get(f[6], f[6]), money(int(f[7]))]
                    for f in found]
            table_dialog(self, "Kết quả tìm kiếm",
                         f"{len(found)} vật phẩm khớp với «{keyword}». Bấm đúp để vào phòng của vật phẩm đó.",
                         ["Phòng", "Trạng thái phòng", "Vật phẩm", "Trạng thái", "Giá"], rows,
                         [int(f[1]) for f in found], lambda room_id: self.win.join_room(int(room_id)))

        self.win.send(["SEARCH_ITEMS", keyword], done)

    def _history(self) -> None:
        def done(lines: list[list[str]]) -> None:
            if lines[0][0] != "OK_HISTORY":
                QMessageBox.warning(self, "Lịch sử", error_text(lines[0]))
                return
            rows = [[f[2], f[4], money(int(f[5])) if f[5] != "0" else "—",
                     "Thắng" if f[6] == "1" else "Tham gia",
                     time.strftime("%d/%m %H:%M", time.localtime(int(f[7])))] for f in lines[1:-1]]
            table_dialog(self, "Lịch sử đấu giá",
                         "Các món đã kết thúc mà bạn từng trả giá hoặc mua ngay. Mới nhất ở trên.",
                         ["Phòng", "Vật phẩm", "Giá cuối", "Kết quả", "Kết thúc lúc"], rows)

        self.win.send(["HISTORY"], done)

    def _logout(self) -> None:
        self.win.send(["LOGOUT"], lambda lines: self.win.show_login())
