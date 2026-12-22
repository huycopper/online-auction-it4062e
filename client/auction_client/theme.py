"""Màu theo chế độ sáng/tối của hệ điều hành. Qt tự đổi palette; mọi màu chữ phải lấy từ đây hoặc
từ palette, không được ghi cứng (chữ đen cứng trên nền tối là chữ biến mất)."""

from __future__ import annotations

from PySide6.QtGui import QGuiApplication, QPalette


def is_dark() -> bool:
    return QGuiApplication.palette().color(QPalette.ColorRole.Window).lightness() < 128


def _pick(light: str, dark: str) -> str:
    return dark if is_dark() else light


def text() -> str:
    """Màu chữ chính: lấy thẳng từ palette nên luôn tương phản với nền."""
    return QGuiApplication.palette().color(QPalette.ColorRole.WindowText).name()


def muted() -> str:
    return _pick("#5b6675", "#9aa4b2")


def faint() -> str:
    return _pick("#8a94a3", "#7a8594")


def accent() -> str:      # giá, cảnh báo nhẹ, hệ thống
    return _pick("#b45309", "#fbbf24")


def good() -> str:
    return _pick("#0f766e", "#2dd4bf")


def bad() -> str:
    return _pick("#b42318", "#f87171")


def mine() -> str:        # tên của chính mình trong chat
    return _pick("#0b5ed7", "#6cb2ff")
