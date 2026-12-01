# Hướng dẫn đọc code

Code server và client được sinh sẵn theo `PROTOCOL.md` v1.1 và `DATA_MODEL.md` v1.1,
rồi chia cho từng người theo bảng "Ai sửa file nào" trong `README.md` mục 3.

**Việc của mỗi người:**

1. Đọc hiểu các file của mình, đủ để tự giải thích được khi thầy hỏi.
2. Chạy thử phần của mình theo mục "Tự kiểm tra" bên dưới.
3. Tìm thấy lỗi thì tự sửa, rồi chạy lại `tests/oap_test.py` cho tới khi ra "Tất cả đều PASS".
4. Muốn đổi hành vi thì sửa tài liệu trước (`PROTOCOL.md` mục 0), rồi mới sửa code.

Lúc sinh code, `make` không có warning, `python3 tests/oap_test.py --slow` pass hết, bản
`make SANITIZE=1` không báo lỗi bộ nhớ, và client đã chạy trọn một phiên đấu giá với 3
cửa sổ, kể cả rớt mạng rồi được gửi bù.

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

Mỗi lệnh đi qua đúng một đường: `net.c` cắt dòng → `dispatch.c` kiểm tra lỗi chung và
gọi hàm xử lý → module của lệnh đó → `reply()` trả lời, `event_commit()` báo cả phòng.

```
server/src/
  main.c       khởi động, tín hiệu Ctrl+C, biến toàn cục          Huy
  net.c        vòng select(), accept, recv/send buffer, framing    Huy
  proto.c      tách field, escape, ghép dòng (line_t)              Huy
  dispatch.c   bảng lệnh, E_UNKNOWN_CMD → E_SYNTAX → E_AUTH, log   Huy
  event.c      v1.1: ev_seq, ring buffer, ACK, gửi lại, gửi bù     Huy
  auth.c       REGISTER, LOGIN, LOGOUT, đá phiên cũ                Huy
  storage.c    đọc ghi data/, ghi .tmp rồi rename()                Huy
  log.c        server.log                                          Huy
  search.c     SEARCH_ITEMS, HISTORY, ROOM_RESULT                  Huy
  room.c       CREATE/LIST/JOIN/LEAVE_ROOM, gửi bù khi vào lại     Minh
  auction.c    START_AUCTION, BID, BUY_NOW, đồng hồ 30 giây        Minh
  item.c       ADD_ITEM, DEL_ITEM, LIST_ITEMS                      Hòa

client/auction_client/                                             Hòa
  protocol.py  escape, tách, ghép dòng: giống hệt proto.c
  net.py       QThread mạng: request lần lượt, ACK, PING, kết nối lại
  models.py    RoomInfo, ItemOnFloor, đổi mã lỗi sang tiếng Việt
  main_window.py  giữ NetThread, chuyển màn hình, tự đăng nhập lại
  login_page.py, lobby_page.py, room_page.py   ba màn hình
```

---

## 3. Phần của từng người

### Huy: lõi server (khoảng 1.900 dòng)

**Đọc theo thứ tự:** `model.h` → `proto.c` → `net.c` (`net_run`, `read_client`,
`next_timeout`) → `dispatch.c` → `auth.c` → `event.c` → `storage.c`.

**Phải tự giải thích được:**
- Vì sao `select()` có timeout, và timeout được tính từ những mốc nào (`next_timeout`).
- Một dòng bị cắt đôi qua hai lần `recv()` thì `read_client` xử lý thế nào.
- Vì sao không `close()` ngay mà đặt cờ `kill` rồi `reap()` ở cuối vòng lặp.
- Luồng gửi lại: `event_commit` đặt `retry_at`, `event_on_ack` xóa, `event_tick` gửi lại
  hoặc đóng kết nối.
- Vì sao ghi `.tmp` rồi `rename()`.

**Tự kiểm tra:** chạy `tests/oap_test.py` các phần "Framing", "Tài khoản", "v1.1".
Thử bằng `nc` với `--nc`: gõ sai số field, escape lạ `\x`, dòng dài hơn 4096 byte.

### Minh: phòng và đấu giá (khoảng 560 dòng)

**Đọc theo thứ tự:** `room.c` (`room_cmd_join` là chỗ quyết định gửi bù hay gửi ảnh
chụp) → `auction.c` (`floor_item`, `auction_cmd_bid`, `close_item`, `start_next`,
`auction_tick`).

**Phải tự giải thích được:**
- Thứ tự kiểm tra lỗi của `BID` và vì sao (`PROTOCOL.md` mục 7).
- Luật gia hạn: `deadline - now <= 30` thì `deadline = now + 30` và `warned = 1`.
- P12: lượt giá đến sau deadline thì chốt món trước rồi mới trả `E_ITEM_CLOSED`.
- "Chốt trước, báo sau": mỗi chỗ đổi dữ liệu đều gọi `storage_save_*` trước `event_commit`.
- `EVT_USER_JOINED` gửi cho cả người vừa vào (v1.1), còn `EVT_USER_LEFT` thì không.

**Tự kiểm tra:** phần "Phòng", "Đấu giá", "Mua ngay" của test, và
`python3 tests/oap_test.py --slow` cho đồng hồ 30 giây.

### Hòa: client và vật phẩm (khoảng 1.400 dòng)

**Đọc theo thứ tự:** `protocol.py` → `net.py` (`_serve`, `_on_event`, `_on_response`)
→ `main_window.py` → `room_page.py` → `item.c`.

**Phải tự giải thích được:**
- Vì sao chỉ luồng mạng ghi socket, và GUI nhận dữ liệu qua `Signal`.
- Luật P6: chỉ gửi request kế tiếp khi request trước đã có response (`inflight`).
- Bảng xử lý event có số: đúng lượt thì áp dụng, trùng thì bỏ qua, hụt số thì ACK lại số cuối.
- Mất kết nối thì `resume_seq()` và `_relogin()` vào lại phòng thế nào.
- Đồng hồ đếm ngược dùng `time.monotonic()` và trừ nửa RTT (`deadline_from`).

**Tự kiểm tra:** mở 3 cửa sổ client, chạy trọn một phiên. Tắt Wi-Fi hoặc tắt server
giữa chừng rồi bật lại: client phải tự nối lại, vào lại phòng, giá hiện đúng.

---

## 4. Còn thiếu, có thể làm thêm

| Việc | Người hợp nhất | Ghi chú |
|---|---|---|
| Chat trong phòng | Hòa | `PROTOCOL.md` mục 10, v1.2. `EVT_CHAT` sẽ là event của phòng, có `ev_seq` |
| Auto-bid | Minh | v1.2, còn phải chốt luật |
| Tìm theo khung giờ | Huy | P14, chờ thầy trả lời |
| Hạn chót đấu giá dùng `CLOCK_MONOTONIC` | Minh | Để chỉnh giờ hệ thống không làm đồng hồ nhảy |
| Cảnh báo bằng âm thanh khi còn 30 giây | Hòa | Chỉ phía client |

**Lưu ý khi demo:** tên đăng nhập phải từ 3 ký tự. Ví dụ trong `PROTOCOL.md` mục 12 dùng
`an` (2 ký tự) nên sẽ bị `E_INVALID`; khi demo hãy dùng `anh`, `binh`, `chi`.
