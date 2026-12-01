"""Mấy widget dùng chung giữa các màn hình."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import (QAbstractItemView, QDialog, QHeaderView, QLabel, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)


def fill_table(table: QTableWidget, rows: list[list[str]], data: list[object] | None = None) -> None:
    """Đổ dữ liệu vào bảng. data[i] (nếu có) gắn vào ô đầu của dòng i, lấy lại bằng row_data()."""
    table.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            cell = QTableWidgetItem(text)
            if c == 0 and data is not None:
                cell.setData(256, data[r])          # Qt.UserRole
            table.setItem(r, c, cell)


def row_data(table: QTableWidget) -> object | None:
    row = table.currentRow()
    if row < 0 or table.item(row, 0) is None:
        return None
    return table.item(row, 0).data(256)


def make_table(headers: list[str]) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    return table


def table_dialog(parent: QWidget, title: str, note: str, headers: list[str], rows: list[list[str]],
                 data: list[object] | None = None,
                 on_activate: Callable[[object], None] | None = None) -> None:
    """Hộp thoại chỉ có một bảng. Bấm đúp một dòng thì gọi on_activate(data của dòng đó)."""
    dlg = QDialog(parent)
    dlg.setWindowTitle(title)
    dlg.resize(760, 420)
    layout = QVBoxLayout(dlg)
    layout.addWidget(QLabel(note))
    table = make_table(headers)
    fill_table(table, rows, data)
    layout.addWidget(table)
    if on_activate is not None:
        def activate() -> None:
            value = row_data(table)
            if value is not None:
                dlg.accept()
                on_activate(value)
        table.doubleClicked.connect(activate)
    dlg.exec()
