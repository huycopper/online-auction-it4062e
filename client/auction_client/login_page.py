"""Màn hình đăng nhập và đăng ký (PROTOCOL.md mục 4)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout,
                               QWidget)

from . import theme
from .models import error_text

if TYPE_CHECKING:
    from .main_window import MainWindow


class LoginPage(QWidget):
    def __init__(self, win: MainWindow) -> None:
        super().__init__()
        self.win = win

        title = QLabel("Đấu giá trực tuyến")
        title.setStyleSheet("font-size: 26px; font-weight: 600;")
        subtitle = QLabel("Đăng nhập để xem phòng và tham gia đấu giá")
        self.subtitle = subtitle
        self._apply_theme()

        self.username = QLineEdit()
        self.username.setPlaceholderText("3–31 ký tự: chữ, số, dấu _")
        self.username.setMaxLength(31)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setMaxLength(64)
        self.password.returnPressed.connect(self._login)

        form = QFormLayout()
        form.addRow("Tên đăng nhập", self.username)
        form.addRow("Mật khẩu", self.password)

        login_btn = QPushButton("Đăng nhập")
        login_btn.setDefault(True)
        login_btn.clicked.connect(self._login)
        register_btn = QPushButton("Đăng ký")
        register_btn.clicked.connect(self._register)
        buttons = QHBoxLayout()
        buttons.addWidget(login_btn)
        buttons.addWidget(register_btn)

        self.message = QLabel("")
        self.message.setWordWrap(True)

        box = QWidget()
        box.setMaximumWidth(420)
        inner = QVBoxLayout(box)
        inner.addWidget(title)
        inner.addWidget(subtitle)
        inner.addSpacing(16)
        inner.addLayout(form)
        inner.addLayout(buttons)
        inner.addWidget(self.message)

        outer = QVBoxLayout(self)
        outer.addStretch(1)
        outer.addWidget(box, 0, Qt.AlignmentFlag.AlignHCenter)
        outer.addStretch(2)

    def _apply_theme(self) -> None:
        self.subtitle.setStyleSheet(f"color: {theme.muted()};")

    def changeEvent(self, event) -> None:      # noqa: N802 (tên hàm của Qt)
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "subtitle"):
            self._apply_theme()

    def reset(self) -> None:
        self.password.clear()
        self.message.clear()

    def show_message(self, text: str, ok: bool = False) -> None:
        self._msg_ok = ok
        self.message.setStyleSheet(f"color: {theme.good() if ok else theme.bad()};")
        self.message.setText(text)

    def _fields(self) -> tuple[str, str] | None:
        user, pw = self.username.text().strip(), self.password.text()
        if not user or not pw:
            self.show_message("Nhập tên đăng nhập và mật khẩu.")
            return None
        return user, pw

    def _login(self) -> None:
        got = self._fields()
        if got is None:
            return
        user, pw = got

        def done(lines: list[list[str]]) -> None:
            if lines[0][0] == "OK_LOGIN":
                self.reset()
                self.win.logged_in(lines[0][1], pw)
            else:
                self.show_message(error_text(lines[0]))

        self.win.send(["LOGIN", user, pw], done)

    def _register(self) -> None:
        got = self._fields()
        if got is None:
            return

        def done(lines: list[list[str]]) -> None:
            if lines[0][0] == "OK_REGISTER":
                self.show_message("Đăng ký thành công. Bấm Đăng nhập để vào.", ok=True)
            else:
                self.show_message(error_text(lines[0]))

        self.win.send(["REGISTER", got[0], got[1]], done)
