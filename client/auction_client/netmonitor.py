"""Quyết định khi nào báo cảnh báo mạng trễ. Thuần Python, không import PySide6, nên test được.

NetworkMonitor nhận các số đo (RTT, request treo, event bị gửi lại, mất
kết nối) và gọi notify(key, level, title, text, sticky) khi cần báo. Phần hiển thị nằm ở
toasts.py. Luật báo xem docs/KE_HOACH_V1.2.md mục 5.3.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable

RTT_WARN = 1.0            # giây: từ ngưỡng này trở lên là "mạng trễ"
RTT_SEVERE = 2.0          # từ ngưỡng này là mức error
RTT_RESET_RATIO = 0.7     # RTT phải xuống dưới 70% ngưỡng thì mới được báo lại
COOLDOWN = 30.0           # giây giữa hai lần báo cùng một loại
STALL_COOLDOWN = 15.0
LOSS_COUNT = 2            # ngần này link_issue ...
LOSS_WINDOW = 10.0        # ... trong ngần này giây thì báo mất gói

Notify = Callable[[str, str, str, str, bool], None]


class NetworkMonitor:
    def __init__(self, notify: Notify, clock: Callable[[], float] = time.monotonic) -> None:
        self._notify = notify
        self._clock = clock
        self._last: dict[str, float] = {}
        self._rtt_armed = True            # false sau khi đã báo, tới khi RTT hồi phục
        self._was_disconnected = False
        self._issues: deque[float] = deque()

    # ---- tiện ích
    def _cooled(self, key: str, cooldown: float) -> bool:
        now = self._clock()
        last = self._last.get(key)
        return last is None or now - last >= cooldown

    def _fire(self, key: str, level: str, title: str, text: str, sticky: bool = False) -> None:
        self._last[key] = self._clock()
        self._notify(key, level, title, text, sticky)

    # ---- RTT cao
    def on_rtt(self, rtt: float) -> None:
        if rtt < RTT_WARN * RTT_RESET_RATIO:
            self._rtt_armed = True
            return
        if rtt < RTT_WARN or not self._rtt_armed or not self._cooled("rtt", COOLDOWN):
            return
        self._rtt_armed = False
        level = "error" if rtt >= RTT_SEVERE else "warn"
        self._fire("rtt", level, "Mạng đang trễ",
                   f"Độ trễ khoảng {rtt * 1000:.0f} ms.")

    # ---- request treo, event bị gửi lại
    def on_stalled(self, waited: float) -> None:
        if not self._cooled("stall", STALL_COOLDOWN):
            return
        self._fire("stall", "warn", "Server chưa phản hồi",
                   f"Đã chờ {waited:.0f} giây. Mạng có thể đang chập chờn…")

    def on_link_issue(self, kind: str) -> None:
        now = self._clock()
        self._issues.append(now)
        while self._issues and now - self._issues[0] > LOSS_WINDOW:
            self._issues.popleft()
        if len(self._issues) >= LOSS_COUNT and self._cooled("loss", COOLDOWN):
            self._fire("loss", "warn", "Mạng đang mất gói",
                       "Có sự kiện bị server gửi lại. Dữ liệu vẫn đầy đủ nhờ cơ chế ACK.")

    # ---- kết nối
    def on_disconnected(self, reason: str) -> None:
        self._was_disconnected = True
        self._fire("conn", "error", "Mất kết nối", f"{reason}. Đang kết nối lại…", sticky=True)

    def on_connected(self) -> None:
        if self._was_disconnected:
            self._was_disconnected = False
            self._fire("conn", "ok", "Đã kết nối lại", "Kết nối tới server đã hồi phục.")
