#!/usr/bin/env python3
"""Smoke test giao diện, chạy không cần server và không cần màn hình (Qt offscreen).

    client/.venv/Scripts/python tests/test_gui_smoke.py      # Windows
    client/.venv/bin/python tests/test_gui_smoke.py          # Linux, macOS

Thay MainWindow.send bằng một hàm ghi lại request, rồi bơm event và response giả vào
RoomPage để kiểm tra: chat có escape HTML, nút làm mới thời gian, auto-bid, toast mạng trễ.
"""

from __future__ import annotations

import os
import sys
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "client"))

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from auction_client.main_window import MainWindow  # noqa: E402
from auction_client.models import RoomInfo  # noqa: E402

app = QApplication.instance() or QApplication([])


class GuiSmokeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.win = MainWindow("127.0.0.1", 1)          # cổng 1: không ai nghe, luồng mạng tự thử lại
        cls.win.username = "binh"
        cls.sent: list[tuple[list[object], object]] = []
        cls.win.send = lambda fields, cb=None: cls.sent.append(([str(x) for x in fields], cb))

    @classmethod
    def tearDownClass(cls) -> None:
        cls.win.net.stop()

    def setUp(self) -> None:
        self.sent.clear()
        self.page = self.win.room_page
        self.page.rtt = 0.05
        self.page.enter(RoomInfo(1, "Do co", "anh", "RUNNING", 3))
        self.sent.clear()

    def start_item(self, seq: str = "3", price: str = "500000", left: str = "120") -> None:
        self.page.handle_event(["EVT_ITEM_START", seq, "1", "7", "Binh gom", "co", "500000", "3000000",
                                price, "-", left])

    def last(self, command: str) -> tuple[list[object], object]:
        found = [s for s in self.sent if s[0][0] == command]
        self.assertTrue(found, f"no {command} was sent: {[s[0] for s in self.sent]}")
        return found[-1]

    # ---- chat
    def test_chat_is_escaped_and_history_is_dimmed(self) -> None:
        self.page.handle_event(["EVT_CHAT", "0", "1", "chi", "1795996800", "cu"])
        self.page.handle_event(["EVT_CHAT", "4", "1", "anh", "1795996900", "<b>x</b> & a|b\nhai"])
        text = self.page.chat.toPlainText()
        self.assertIn("<b>x</b> & a|b", text)           # hiện nguyên văn, không thành chữ đậm
        self.assertIn("anh (chủ phòng)", text)
        self.assertIn("chi", text)
        self.assertNotIn("<b>x</b>", self.page.chat.toHtml().replace("&lt;b&gt;x&lt;/b&gt;", ""))

    def test_send_chat_validates_and_restores_on_error(self) -> None:
        self.page.chat_input.setText("   ")
        self.page._send_chat()
        self.assertEqual(self.sent, [])
        self.page.chat_input.setText("xin chao")
        self.page._send_chat()
        fields, cb = self.last("CHAT")
        self.assertEqual(fields, ["CHAT", "xin chao"])
        self.assertEqual(self.page.chat_input.text(), "")
        cb([["ERR", "E_RATE_LIMIT", "Too many messages, slow down"]])
        self.assertEqual(self.page.chat_input.text(), "xin chao")      # trả lại nội dung
        self.page.chat_input.setText("a" * 501)
        self.sent.clear()
        self.page._send_chat()
        self.assertEqual(self.sent, [])                                  # quá 500 byte: không gửi

    # ---- làm mới thời gian
    def test_refresh_time_shows_server_number(self) -> None:
        self.start_item()
        self.assertTrue(self.page.refresh_btn.isEnabled())
        self.page.refresh_time()
        self.assertFalse(self.page.refresh_btn.isEnabled())
        self.assertEqual(self.page.refresh_btn.text(), "Đang hỏi…")
        before = len(self.sent)
        self.page.refresh_time()                                         # bấm dồn: bị chặn
        self.assertEqual(len(self.sent), before)
        _, cb = self.last("TIME_LEFT")
        cb([["OK_TIME_LEFT", "1", "7", "28", "27400", "520000", "chi"]])
        self.assertIn("Server: còn 28 giây", self.page.server_time.text())
        self.assertIn("lệch", self.page.server_time.text())              # local 120 s, server 28 s
        self.assertLess(abs(self.page.item.seconds_left() - 27.4), 0.5)
        self.assertEqual(self.page.item.current_price, 520000)
        self.assertEqual(self.page.item.leader, "chi")
        self.assertTrue(self.page.refresh_btn.isEnabled())

    def test_refresh_time_error_clears_label(self) -> None:
        self.start_item()
        self.page.refresh_time()
        _, cb = self.last("TIME_LEFT")
        cb([["ERR", "E_ROOM_STATE", "Auction is not running"]])
        self.assertEqual(self.page.server_time.text(), "")
        self.assertTrue(self.page.refresh_btn.isEnabled())

    # ---- auto-bid
    def test_auto_bid_lifecycle(self) -> None:
        self.start_item()
        self.page.auto_input.setText("400000")                           # thấp hơn giá tối thiểu
        with mock.patch("auction_client.room_page.QMessageBox.information") as info:
            self.page._auto_set()
            self.assertTrue(info.called)                                 # báo lỗi, không mở hộp thoại thật
        self.assertFalse([s for s in self.sent if s[0][0] == "AUTO_BID"])
        self.page.auto_input.setText("900.000")
        self.page._auto_set()
        fields, cb = self.last("AUTO_BID")
        self.assertEqual(fields, ["AUTO_BID", "7", "900000"])
        cb([["OK_AUTO_BID", "7", "900000"]])
        self.assertEqual(self.page.auto_max, 900000)
        self.assertIn("900.000", self.page.auto_label.text())
        self.assertEqual(self.page.auto_btn.text(), "Cập nhật trần")
        # người khác dẫn mà giá + 10.000 vượt trần: auto-bid đã dừng
        self.page.handle_event(["EVT_NEW_BID", "4", "1", "7", "900000", "chi", "100"])
        self.assertIsNone(self.page.auto_max)
        self.assertIn("đã dừng", self.page.auto_label.text())

    def test_auto_bid_stays_when_still_in_range_and_marks_auto_bids(self) -> None:
        self.start_item()
        self.page.auto_max = 900000
        self.page.handle_event(["EVT_NEW_BID", "4", "1", "7", "600000", "chi", "100"])
        self.assertEqual(self.page.auto_max, 900000)
        self.page.handle_event(["EVT_NEW_BID", "5", "1", "7", "610000", "binh", "100"])
        self.assertIn("auto-bid trả hộ", self.page.log.item(0).text())

    def test_status_query_on_snapshot_and_owner_disabled(self) -> None:
        self.start_item(seq="0")                                         # ảnh chụp khi vào phòng
        fields, cb = self.last("AUTO_BID_STATUS")
        self.assertEqual(fields, ["AUTO_BID_STATUS", "7"])
        cb([["OK_AUTO_BID_STATUS", "7", "800000"]])
        self.assertEqual(self.page.auto_max, 800000)
        self.page.enter(RoomInfo(2, "Cua toi", "binh", "RUNNING", 1))     # binh là chủ phòng
        self.page.handle_event(["EVT_ITEM_START", "1", "2", "9", "X", "", "100000", "0", "100000", "-", "60"])
        self.assertFalse(self.page.auto_btn.isEnabled())
        self.assertFalse(self.page.bid_btn.isEnabled())

    def test_sold_clears_auto_bid(self) -> None:
        self.start_item()
        self.page.auto_max = 900000
        self.page.handle_event(["EVT_ITEM_SOLD", "9", "1", "7", "650000", "chi", "AUCTION"])
        self.assertIsNone(self.page.auto_max)
        self.assertIsNone(self.page.item)

    # ---- cảnh báo mạng
    def test_toasts_for_disconnect(self) -> None:
        self.win.monitor.on_disconnected("Server đã đóng kết nối")
        self.assertIn("conn", self.win.toasts._toasts)
        self.win.monitor.on_connected()
        self.assertEqual(self.win.toasts._toasts["conn"].title.text(), "Đã kết nối lại")
        self.win.toasts.hide_toast("conn")
        self.assertNotIn("conn", self.win.toasts._toasts)

    def test_ping_badge_colours(self) -> None:
        for rtt, colour in ((0.05, "#15803d"), (0.5, "#ca8a04"), (1.5, "#b42318")):
            self.win._on_rtt(rtt)
            self.assertIn(colour, self.win.ping_label.styleSheet())
        self.assertIn("1500 ms", self.win.ping_label.text())
        self.win.toasts.hide_toast("rtt")                 # ping 1,5 s cũng bật toast "mạng trễ"

    def test_bid_too_low_shows_new_price_and_time(self) -> None:
        self.start_item()
        item_id = self.page.item.item_id
        self.page._after_bid([["ERR", "E_BID_TOO_LOW", "Minimum bid is 710000"]])
        self.assertEqual(self.page.amount.text(), "710000")
        self.assertEqual(self.page.item.current_price, 700000)
        sync = [s for s in self.sent if s[0] == ["TIME_LEFT"]]
        self.assertTrue(sync, "asks TIME_LEFT right away")
        sync[-1][1]([["OK_TIME_LEFT", "9", str(item_id), "12", "12400", "720000", "chi"]])
        self.assertEqual(self.page.item.current_price, 720000)
        self.assertEqual(self.page.item.leader, "chi")
        self.assertEqual(self.page.amount.text(), "730000")
        self.assertAlmostEqual(self.page.item.seconds_left(), 12.4, delta=0.3)

    # ---- v1.2.1
    def test_bid_at_buy_now_price_asks_first(self) -> None:
        self.start_item()
        self.page.amount.setText("3000000")
        with mock.patch("auction_client.room_page.QMessageBox.question",
                        return_value=QMessageBox.StandardButton.No) as ask:
            self.page._bid()
        ask.assert_called_once()
        self.assertFalse([s for s in self.sent if s[0][0] == "BID"], "declined: no BID sent")
        self.page.amount.setText("6000000")                # gấp hơn 10 lần giá nhưng đã quá giá mua ngay
        with mock.patch("auction_client.room_page.QMessageBox.question",
                        return_value=QMessageBox.StandardButton.Yes):
            self.page._bid()
        self.assertEqual(self.last("BID")[0], ["BID", "7", "6000000"])

    def test_bid_with_extra_zero_asks_first(self) -> None:
        self.page.handle_event(["EVT_ITEM_START", "3", "1", "7", "Binh gom", "co", "500000", "0",
                                "500000", "-", "120"])
        self.page.amount.setText("51000000")
        with mock.patch("auction_client.room_page.QMessageBox.question",
                        return_value=QMessageBox.StandardButton.No) as ask:
            self.page._bid()
        ask.assert_called_once()
        self.assertFalse([s for s in self.sent if s[0][0] == "BID"])
        self.page.amount.setText("510000")                 # giá thường: không hỏi
        with mock.patch("auction_client.room_page.QMessageBox.question") as ask:
            self.page._bid()
        ask.assert_not_called()
        self.assertEqual(self.last("BID")[0], ["BID", "7", "510000"])

    def test_time_is_synced_on_warning_and_extension(self) -> None:
        self.start_item(left="40")
        _, cb = self.last("TIME_LEFT")                      # tự hỏi khi món lên sàn
        cb([["OK_TIME_LEFT", "1", "7", "39", "39400", "500000", "-"]])
        self.assertAlmostEqual(self.page.item.seconds_left(), 39.4, delta=0.2)
        self.sent.clear()
        self.page.handle_event(["EVT_NEW_BID", "4", "1", "7", "510000", "chi", "29"])
        self.page.handle_event(["EVT_TIME_EXTENDED", "5", "1", "7", "29"])
        _, cb = self.last("TIME_LEFT")                      # tự hỏi lại sau khi gia hạn
        cb([["OK_TIME_LEFT", "1", "7", "29", "29950", "510000", "chi"]])
        self.assertAlmostEqual(self.page.item.seconds_left(), 29.95, delta=0.2)

    def test_close_room_only_for_owner_and_asks_first(self) -> None:
        self.start_item()
        self.assertFalse(self.page.close_btn.isVisibleTo(self.page), "binh is not the owner")
        self.page.enter(RoomInfo(2, "Phong binh", "binh", "RUNNING", 2))
        self.start_item()
        self.page.handle_event(["EVT_NEW_BID", "4", "2", "7", "510000", "chi", "90"])
        self.assertTrue(self.page.close_btn.isVisibleTo(self.page))
        with mock.patch("auction_client.room_page.QMessageBox.question",
                        return_value=QMessageBox.StandardButton.No) as ask:
            self.page._close_room()
        self.assertIn("chi", ask.call_args[0][2])         # nói rõ món sẽ bán cho người đang dẫn
        self.assertFalse([s for s in self.sent if s[0][0] == "CLOSE_ROOM"])
        with mock.patch("auction_client.room_page.QMessageBox.question",
                        return_value=QMessageBox.StandardButton.Yes):
            self.page._close_room()
        fields, cb = self.last("CLOSE_ROOM")
        self.assertEqual(fields, ["CLOSE_ROOM", "2"])
        cb([["OK_ROOM_CLOSED", "2"]])
        self.page.handle_event(["EVT_ITEM_SOLD", "5", "2", "7", "510000", "chi", "AUCTION"])
        self.page.handle_event(["EVT_AUCTION_END", "6", "2"])
        self.assertFalse(self.page.close_btn.isVisibleTo(self.page))

    def test_leave_without_auto_bid_sends_leave_room(self) -> None:
        self.page._leave()
        self.assertEqual(self.last("LEAVE_ROOM")[0], ["LEAVE_ROOM"])


if __name__ == "__main__":
    unittest.main()
