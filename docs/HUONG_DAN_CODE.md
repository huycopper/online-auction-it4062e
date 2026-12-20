# Hướng dẫn đọc code

Bản đồ code của v1.2.1 và phần mỗi người phải tự giải thích được khi thầy hỏi. Code làm
đúng theo `PROTOCOL.md` v1.2.1 và `DATA_MODEL.md` v1.2.1. Chia người theo
[`PHAN_CONG.md`](PHAN_CONG.md): mỗi người 8 điểm lõi, mỗi file một người phụ trách (bảng
"Ai sửa file nào" trong `README.md` mục 3).

Trạng thái v1.2.1: `make` và `make SANITIZE=1` không có warning, `python3 tests/oap_test.py
--slow` pass hết (cả bản AddressSanitizer), các test client (`test_client_logic.py`,
`test_gui_smoke.py`, `test_net_thread.py`) pass.

**Việc của mỗi người:**

1. Đọc hiểu các file của mình, đủ để tự giải thích được khi thầy hỏi.
2. Chạy thử phần của mình theo mục "Tự kiểm tra" bên dưới.
3. Tìm thấy lỗi thì sửa, rồi chạy lại `tests/oap_test.py` cho tới khi ra "Tất cả đều PASS".
4. Muốn đổi hành vi thì sửa tài liệu trước (`PROTOCOL.md` mục 0), rồi mới sửa code.

---

## 1. Chạy toàn bộ trong 3 bước

```bash
# 1. Server (Ubuntu hoặc WSL), từ thư mục gốc của repo
make -C server
./server/build/server 5500 ./data

# 2. Client (Windows), mỗi người chơi một cửa sổ
cd client
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m auction_client --port 5500

# 3. Test tự động (Ubuntu hoặc WSL)
python3 tests/oap_test.py
```

---

## 2. Bản đồ code

Mỗi lệnh đi qua đúng một đường: `net.c` cắt dòng và đóng mốc tới → `dispatch.c` kiểm tra
lỗi chung và gọi hàm xử lý → module của lệnh đó → `reply()` trả lời, `event_commit()` báo cả
phòng.

```
server/src/
  main.c       khởi động, tín hiệu Ctrl+C, khóa server.lock          Huy
  net.c        vòng select(), accept, recv/send buffer, framing,     Huy
               mốc tới của từng dòng, giới hạn kết nối và request
  proto.c      tách field, escape, ghép dòng (line_t)                Huy
  dispatch.c   bảng lệnh, E_UNKNOWN_CMD → E_SYNTAX → E_AUTH, log      Huy
  auth.c       REGISTER, LOGIN, LOGOUT, đá phiên cũ, khóa đăng nhập   Huy
  log.c        server.log                                            Huy
  storage.c    đọc ghi data/, ghi .tmp rồi rename()                  Huy
  search.c     SEARCH_ITEMS, HISTORY, ROOM_RESULT                    Huy
  event.c      ev_seq, ring buffer, ACK, gửi lại, gửi bù             Huy
  room.c       JOIN/LEAVE_ROOM, gửi bù hoặc ảnh chụp khi vào phòng   Minh
  auction.c    START_AUCTION, BID, BUY_NOW, TIME_LEFT, CLOSE_ROOM,   Minh
               đồng hồ 30 giây, ân hạn 1 giây
  autobid.c    AUTO_BID, trả hộ, nén chuỗi trả giá qua lại           Minh
  clock.c      clock_ms(): đồng hồ đơn điệu cho mọi hẹn giờ          Minh
  lobby.c      CREATE_ROOM, LIST_ROOMS, tối đa 3 phòng mở            Hòa
  item.c       ADD_ITEM, DEL_ITEM, LIST_ITEMS                        Hòa
  chat.c       CHAT, giới hạn tốc độ, lịch sử 20 tin                 Hòa

client/auction_client/                                               Hòa
  protocol.py  escape, tách, ghép dòng: giống hệt proto.c
  net.py       QThread mạng: request lần lượt, ACK, PING, kết nối lại, đo RTT,
               phát tín hiệu request treo / event bị gửi lại, --fake-delay-ms để demo
  netmonitor.py  quyết định khi nào báo mạng trễ (thuần Python, có unit test)
  toasts.py    thông báo nổi không modal ở góc cửa sổ
  models.py    RoomInfo, ItemOnFloor, đổi mã lỗi sang tiếng Việt
  main_window.py  giữ NetThread, chuyển màn hình, huy hiệu ping, tự đăng nhập lại
  login_page.py, lobby_page.py, room_page.py   ba màn hình
```

---

## 3. Phần của từng người

### Huy: server core (khoảng 1.860 dòng C)

**Dòng điểm:** Stream handling 1, Socket I/O 2, Tài khoản 2, Đăng nhập và phiên 2, Ghi log 1.
Nâng cao: không mất event (xác nhận, gửi lại, gửi bù), tìm kiếm và lịch sử, giới hạn đăng ký
và đăng nhập.

**Đọc theo thứ tự:** `model.h` → `proto.c` → `net.c` (`net_run`, `read_client`,
`next_timeout`) → `dispatch.c` → `auth.c` → `log.c` → `storage.c` → `event.c` → `search.c`.

**Phải tự giải thích được:**
- Vì sao `select()` có timeout, và timeout được tính từ những mốc nào (`next_timeout`).
- Một dòng bị cắt đôi qua hai lần `recv()` thì `read_client` xử lý thế nào.
- Vì sao server đọc hết các socket rồi mới chạy hẹn giờ, và mốc tới của mỗi dòng lấy ở đâu.
- Vì sao không `close()` ngay mà đặt cờ `kill` rồi `reap()` ở cuối vòng lặp.
- Mật khẩu băm bằng `crypt()` SHA-512 (`$6$`), và vì sao log không bao giờ ghi mật khẩu.
- Đăng nhập cùng tài khoản ở máy thứ hai thì phiên cũ bị đá (`EVT_KICKED`).
- Luồng gửi lại: `event_commit` đặt `retry_at`, `event_on_ack` xóa, `event_tick` gửi lại
  theo lô 32 event hoặc đóng kết nối sau 3 lần.
- "Chốt trước, báo sau": mỗi chỗ đổi dữ liệu đều gọi `storage_save_*` trước `event_commit`.
  Vì sao ghi `.tmp` rồi `rename()`.
- Các giới hạn chống lạm dụng: 20 tài khoản mỗi IP mỗi giờ, khóa 30 giây sau 5 lần sai mật
  khẩu, 32 kết nối mỗi IP, xô token 200 request hồi 40 mỗi giây.

**Tự kiểm tra:** chạy `tests/oap_test.py` các phần "Framing và lỗi chung", "Tài khoản và
phiên", "v1.1: gửi lại khi thiếu ACK…", "Tìm kiếm, lịch sử, kết quả", "Tắt server và bật
lại", "v1.2.1: chống lạm dụng", và phần `LOGOUT`.
Thử bằng `nc` với `--nc`: gõ sai số field, escape lạ `\x`, dòng dài hơn 4096 byte.

### Minh: server business logic (khoảng 920 dòng C)

**Dòng điểm:** Kiểm soát truy cập phòng 1, Vào phòng 2, Trả giá 2, Mua ngay 1, Cảnh báo 30
giây và gia hạn 2. Nâng cao: auto-bid, hạn chót công bằng và nút làm mới thời gian.

**Đọc theo thứ tự:** `room.c` (`room_cmd_join` là chỗ quyết định gửi bù hay gửi ảnh
chụp) → `clock.c` → `auction.c` (`auction_floor_item`, `auction_cmd_bid`, `close_item`,
`start_next`, `auction_tick`, `auction_cmd_time_left`, `auction_cmd_close_room`) →
`autobid.c`.

**Phải tự giải thích được:**
- Ai được làm gì trong phòng: `E_PERMISSION`, `E_IN_ROOM`, `E_NOT_IN_ROOM`
  (`PROTOCOL.md` mục 13), kể cả các chỗ kiểm tra nằm trong `lobby.c` và `item.c`.
- Thứ tự kiểm tra lỗi của `BID` và vì sao (`PROTOCOL.md` mục 7).
- Luật gia hạn: còn ≤ 30 giây thì `deadline = now + 30000 ms` và `warned = 1`.
- P12 và ân hạn 1 giây: lượt giá tới sau `deadline + BID_GRACE_MS` thì chốt món trước rồi mới
  trả `E_ITEM_CLOSED`.
- Vì sao mọi hẹn giờ dùng `CLOCK_MONOTONIC`, và vì sao `seconds_left` làm tròn xuống.
- `CLOSE_ROOM`: món đang đấu bán cho người dẫn (hoặc không bán được), các món chờ thành
  `UNSOLD`.
- Thuật toán nén chuỗi trả giá của auto-bid (`autobid_resolve`, `THIET_KE_V1.2.md` mục 3)
  và luật hòa trần: người đang dẫn thắng.
- `EVT_USER_JOINED` gửi cho cả người vừa vào, còn `EVT_USER_LEFT` thì không.

**Tự kiểm tra:** phần "Phòng" (`JOIN_ROOM`), "Đấu giá", "Mua ngay, món kế tiếp, kết thúc",
"v1.2: TIME_LEFT và AUTO_BID", "v1.2.1: auto-bid hòa trần…", "v1.2.1: chủ phòng kết thúc phòng",
phần `LEAVE_ROOM`, và `python3 tests/oap_test.py --slow` cho đồng hồ 30 giây và 1 giây ân hạn.

### Hòa: client và module vật phẩm (khoảng 350 dòng C + 1.850 dòng Python)

**Dòng điểm:** Tạo phòng 1, Liệt kê phòng 1, Tạo vật phẩm 2, Xóa vật phẩm 1, GUI 3.
Nâng cao: chat, tự nối lại khi rớt mạng, hiện độ trễ mạng. Khác: slide cuối kỳ và báo cáo.

**Đọc theo thứ tự:** `protocol.py` → `net.py` (`_serve`, `_on_event`, `_on_response`)
→ `main_window.py` → `lobby_page.py` → `room_page.py` → `netmonitor.py` → `lobby.c` →
`item.c` → `chat.c`.

**Phải tự giải thích được:**
- Vì sao chỉ luồng mạng ghi socket, và GUI nhận dữ liệu qua `Signal`.
- Luật P6: chỉ gửi request kế tiếp khi request trước đã có response (`inflight`).
- Bảng xử lý event có số: đúng lượt thì áp dụng, trùng thì bỏ qua, hụt số thì ACK lại số cuối.
- Mất kết nối thì `resume_seq()` và `_relogin()` vào lại phòng thế nào.
- Đồng hồ đếm ngược dùng `time.monotonic()` và trừ nửa RTT; client tự gửi `TIME_LEFT` khi món
  lên sàn, khi có cảnh báo 30 giây và sau mỗi lần gia hạn.
- Huy hiệu ping xanh / vàng / đỏ (dưới 300 ms, dưới 1 giây, từ 1 giây trở lên), và khi nào
  hiện thông báo mạng trễ.
- Sau `E_BID_TOO_LOW`, client điền sẵn giá tối thiểu và tự hỏi `TIME_LEFT`.
- P9: người tạo phòng tự vào phòng luôn. Chỉ chủ phòng được thêm, xóa món, và chỉ khi
  phòng còn `WAITING`. Mỗi người tối đa 3 phòng chưa kết thúc.
- Chat: giới hạn 5 tin mỗi 10 giây, 20 tin cũ cho người vào sau, không ghi nội dung vào log.

**Tự kiểm tra:** phần "Phòng" (`CREATE_ROOM`, `LIST_ROOMS`), "Vật phẩm" và "v1.2: CHAT" của
test; `tests/test_client_logic.py`, `tests/test_gui_smoke.py`, `tests/test_net_thread.py`.
Mở 3 cửa sổ client, chạy trọn một phiên. Tắt Wi-Fi hoặc tắt server giữa chừng rồi bật lại:
client phải tự nối lại, vào lại phòng, giá hiện đúng.

---

## 4. Còn có thể làm thêm

| Việc | Người làm | Ghi chú |
|---|---|---|
| Tìm theo khung giờ | Huy | P14: chốt một cách hiểu trong `PROTOCOL.md` mục 14 trước |
| Thống kê trong lịch sử đấu giá | Huy | Số phiên tham gia, số món thắng, tổng tiền |
| Hàm kiểm tra bất biến | Minh | Kiểm tra `DATA_MODEL.md` mục 9 sau mỗi lệnh, chỉ bật khi chạy test |
| Khôi phục deadline sau khi server khởi động lại | Minh | Hiện phòng đang chạy chuyển `FINISHED` (P17) |
| Cảnh báo bằng âm thanh khi còn 30 giây | Hòa | Chỉ phía client |

**Lưu ý khi demo:** tên đăng nhập phải từ 3 ký tự. Ví dụ trong `PROTOCOL.md` mục 12 dùng
`an` (2 ký tự) nên sẽ bị `E_INVALID`; khi demo hãy dùng `anh`, `binh`, `chi`.
