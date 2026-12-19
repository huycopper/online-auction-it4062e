"""Thông báo nổi (toast) ở góc trên phải cửa sổ. Không modal, không chặn bàn phím.

Cảnh báo mạng trễ phải dùng cái này, không dùng QMessageBox.exec(): hộp thoại modal sẽ chặn
người dùng đúng lúc họ cần gõ giá và bấm Trả giá.
"""

from __future__ import annotations

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout, QWidget)

COLORS = {"ok": "#0f766e", "warn": "#b45309", "error": "#b42318"}
MAX_TOASTS = 3
WIDTH = 340
MARGIN = 12


class _Toast(QFrame):
    def __init__(self, host: ToastHost, key: str) -> None:
        super().__init__(host)
        self.host, self.key = host, key
        self.setObjectName("toast")
        self.setFixedWidth(WIDTH)
        self.title = QLabel()
        self.title.setStyleSheet("font-weight: 700; color: white;")
        self.body = QLabel()
        self.body.setWordWrap(True)
        self.body.setStyleSheet("color: white;")
        close = QPushButton("×")
        close.setFixedSize(22, 22)
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.setStyleSheet("QPushButton { color: white; border: none; font-size: 16px; }")
        close.clicked.connect(lambda: host.hide_toast(key))

        head = QHBoxLayout()
        head.addWidget(self.title, 1)
        head.addWidget(close)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 8, 10)
        layout.addLayout(head)
        layout.addWidget(self.body)

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(18)
        shadow.setOffset(0, 3)
        self.setGraphicsEffect(shadow)

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(lambda: host.hide_toast(key))

    def set_content(self, level: str, title: str, text: str, sticky: bool, timeout_ms: int) -> None:
        self.setStyleSheet(f"#toast {{ background: {COLORS.get(level, COLORS['warn'])}; "
                           "border-radius: 8px; }")
        self.title.setText(title)
        self.body.setText(text)
        self.timer.stop()
        if not sticky:
            self.timer.start(timeout_ms)
        self.adjustSize()


class ToastHost(QWidget):
    """Con của cửa sổ chính, phủ lên góc trên phải. Cùng key thì cập nhật toast đang có."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self._toasts: dict[str, _Toast] = {}
        self.hide()

    def show_toast(self, key: str, level: str, title: str, text: str, sticky: bool = False,
                   timeout_ms: int = 6000) -> None:
        toast = self._toasts.get(key)
        if toast is None:
            if len(self._toasts) >= MAX_TOASTS:               # bỏ cái cũ nhất
                self.hide_toast(next(iter(self._toasts)))
            toast = _Toast(self, key)
            self._toasts[key] = toast
        toast.set_content(level, title, text, sticky, timeout_ms)
        toast.show()
        self.relayout()
        if level == "error" and key == "late":
            from PySide6.QtWidgets import QApplication
            QApplication.beep()

    def hide_toast(self, key: str) -> None:
        toast = self._toasts.pop(key, None)
        if toast is not None:
            toast.hide()
            toast.deleteLater()
        self.relayout()

    def relayout(self) -> None:
        """Xếp các toast từ trên xuống ở góc trên phải; host chỉ rộng bằng vùng toast."""
        parent = self.parentWidget()
        if parent is None:
            return
        y = 0
        for toast in self._toasts.values():
            toast.move(0, y)
            y += toast.height() + 8
        if not self._toasts:
            self.hide()
            return
        self.setGeometry(parent.width() - WIDTH - MARGIN, MARGIN + 28, WIDTH, y)
        self.show()
        self.raise_()
