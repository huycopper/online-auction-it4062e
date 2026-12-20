"""Dữ liệu client giữ trong RAM (DATA_MODEL.md mục 10). Client không lưu gì xuống đĩa."""

from __future__ import annotations

import math
import time
from dataclasses import dataclass


@dataclass
class RoomInfo:            # một dòng ROOM|..., hoặc từ OK_JOINED
    room_id: int
    name: str
    owner: str
    status: str            # WAITING / RUNNING / FINISHED
    member_count: int
    item_count: int = 0


@dataclass
class ItemOnFloor:         # từ EVT_ITEM_START, cập nhật bằng EVT_NEW_BID
    room_id: int
    item_id: int
    name: str
    desc: str
    start_price: int
    buynow_price: int      # 0 = không có
    current_price: int
    leader: str | None     # "-" trong protocol thành None
    deadline: float        # time.monotonic() lúc hết giờ, đã trừ nửa RTT

    def seconds_left(self) -> float:
        return max(0.0, self.deadline - time.monotonic())

    def shown_seconds(self) -> int:
        return math.ceil(self.seconds_left())

    def min_bid(self) -> int:
        return self.current_price + MIN_INCREMENT


MIN_INCREMENT = 10000
MAX_CHAT_BYTES = 500


def deadline_from(seconds_left: int, rtt: float) -> float:
    """Server gửi số giây còn lại (v1.2.1: làm tròn xuống, nên đồng hồ không bao giờ chạy quá
    giờ thật). Event tới chậm khoảng nửa RTT, nên trừ đi phần đó. `rtt` ở đây là RTT thật của
    đường truyền, không gồm độ trễ giả lập của --fake-delay-ms (chỉ làm chậm chiều gửi đi)."""
    return time.monotonic() + seconds_left - rtt / 2


PING_GOOD = 0.3      # giây: dưới ngưỡng này huy hiệu ping màu xanh
PING_FAIR = 1.0      # dưới ngưỡng này màu vàng, từ đây trở lên màu đỏ


def ping_level(rtt: float) -> tuple[str, str]:
    """RTT (giây) → (mức, màu nền) cho huy hiệu ping ở thanh trạng thái."""
    if rtt < PING_GOOD:
        return "good", "#15803d"
    if rtt < PING_FAIR:
        return "fair", "#ca8a04"
    return "poor", "#b42318"


def money(v: int) -> str:
    """850000 → '850.000 đ'. Chỉ để hiển thị; gửi đi luôn là số trơn."""
    return f"{v:,}".replace(",", ".") + " đ"


ERROR_TEXT = {
    "E_UNKNOWN_CMD": "Lệnh không hợp lệ.",
    "E_SYNTAX": "Sai định dạng dữ liệu.",
    "E_INVALID": "Giá trị không hợp lệ.",
    "E_AUTH": "Bạn cần đăng nhập trước.",
    "E_EXISTS": "Tên đăng nhập đã có người dùng.",
    "E_CREDENTIAL": "Sai tên đăng nhập hoặc mật khẩu.",
    "E_ALREADY_LOGGED": "Kết nối này đã đăng nhập rồi.",
    "E_NOT_FOUND": "Không tìm thấy phòng hoặc vật phẩm.",
    "E_PERMISSION": "Bạn không có quyền làm việc này.",
    "E_IN_ROOM": "Bạn đang ở trong một phòng khác.",
    "E_NOT_IN_ROOM": "Bạn chưa vào phòng nào.",
    "E_ROOM_STATE": "Phòng không ở đúng trạng thái cho việc này.",
    "E_NO_ITEM": "Phòng chưa có vật phẩm nào.",
    "E_ITEM_CLOSED": "Vật phẩm này đã đóng.",
    "E_BID_TOO_LOW": "Giá trả quá thấp.",
    "E_SELF_BID": "Bạn đang giữ giá cao nhất rồi.",
    "E_NO_BUYNOW": "Vật phẩm này không mua ngay được.",
    "E_RATE_LIMIT": "Bạn gửi quá nhanh, chờ vài giây rồi thử lại.",
    "E_AUTO_MAX": "Trần tự động phải thấp hơn giá mua ngay.",
    "E_LIMIT": "Bạn đã có 3 phòng chưa kết thúc. Vào một phòng cũ và bấm «Kết thúc phòng» trước.",
    "E_INTERNAL": "Lỗi server.",
    "E_DISCONNECTED": "Mất kết nối tới server.",
}


def error_text(fields: list[str]) -> str:
    """Thông báo dễ hiểu, chọn theo <code> chứ không theo câu tiếng Anh (PROTOCOL.md mục 2)."""
    code = fields[1] if len(fields) > 1 else ""
    text = ERROR_TEXT.get(code, "Có lỗi xảy ra.")
    if code == "E_BID_TOO_LOW" and len(fields) > 2 and fields[2].startswith("Minimum bid is "):
        text += f" Tối thiểu {money(int(fields[2].rsplit(' ', 1)[1]))}."
    if code == "E_INVALID" and len(fields) > 2:
        text += f" ({fields[2]})"
    return text
