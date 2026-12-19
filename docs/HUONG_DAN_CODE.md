# Hướng dẫn đọc code

Code server và client được sinh sẵn theo `PROTOCOL.md` v1.1 và `DATA_MODEL.md` v1.1,
rồi chia cho từng người theo [`PHAN_CONG.md`](PHAN_CONG.md): mỗi người 8 điểm lõi, mỗi file một
người phụ trách (bảng "Ai sửa file nào" trong `README.md` mục 3).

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
  main.c       khởi động, tín hiệu Ctrl+C, biến toàn cục          Minh
  net.c        vòng select(), accept, recv/send buffer, framing    Minh
  proto.c      tách field, escape, ghép dòng (line_t)              Minh
  dispatch.c   bảng lệnh, E_UNKNOWN_CMD → E_SYNTAX → E_AUTH, log   Minh
  auth.c       REGISTER, LOGIN, LOGOUT, đá phiên cũ                Minh
  log.c        server.log                                          Minh
  search.c     SEARCH_ITEMS, HISTORY, ROOM_RESULT                  Minh
  room.c       JOIN/LEAVE_ROOM, gửi bù khi vào lại                 Huy
  auction.c    START_AUCTION, BID, BUY_NOW, đồng hồ 30 giây        Huy
  event.c      v1.1: ev_seq, ring buffer, ACK, gửi lại, gửi bù     Huy
  storage.c    đọc ghi data/, ghi .tmp rồi rename()                Huy
  autobid.c    v1.2: AUTO_BID, trả hộ, nén chuỗi trả giá qua lại   Huy
  chat.c       v1.2: CHAT, giới hạn tốc độ, lịch sử 20 tin         Hòa
  lobby.c      CREATE_ROOM, LIST_ROOMS                             Hòa
  item.c       ADD_ITEM, DEL_ITEM, LIST_ITEMS                      Hòa

client/auction_client/                                             Hòa
  protocol.py  escape, tách, ghép dòng: giống hệt proto.c
  net.py       QThread mạng: request lần lượt, ACK, PING, kết nối lại, phát tín hiệu
               request treo / event bị gửi lại, --fake-delay-ms để demo
  netmonitor.py  v1.2: quyết định khi nào báo mạng trễ (thuần Python, có unit test)
  toasts.py    v1.2: thông báo nổi không modal ở góc cửa sổ
  models.py    RoomInfo, ItemOnFloor, đổi mã lỗi sang tiếng Việt
  main_window.py  giữ NetThread, chuyển màn hình, tự đăng nhập lại
  login_page.py, lobby_page.py, room_page.py   ba màn hình
```

---

## 3. Phần của từng người

### Minh: kết nối và tài khoản (khoảng 1.160 dòng)

**Dòng điểm:** Stream handling 1, Socket I/O 2, Tài khoản 2, Đăng nhập và phiên 2, Ghi log 1.
Nâng cao: tìm kiếm, lịch sử, kết quả phòng.

**Đọc theo thứ tự:** `model.h` → `proto.c` → `net.c` (`net_run`, `read_client`,
`next_timeout`) → `dispatch.c` → `auth.c` → `log.c` → `search.c`.

**Phải tự giải thích được:**
- Vì sao `select()` có timeout, và timeout được tính từ những mốc nào (`next_timeout`).
- Một dòng bị cắt đôi qua hai lần `recv()` thì `read_client` xử lý thế nào.
- Vì sao không `close()` ngay mà đặt cờ `kill` rồi `reap()` ở cuối vòng lặp.
- Mật khẩu băm bằng `crypt()` SHA-512 (`$6$`), và vì sao log không bao giờ ghi mật khẩu.
- Đăng nhập cùng tài khoản ở máy thứ hai thì phiên cũ bị đá (`EVT_KICKED`).

**Tự kiểm tra:** chạy `tests/oap_test.py` các phần "Framing và lỗi chung", "Tài khoản và
phiên", "Tìm kiếm, lịch sử, kết quả", và phần `LOGOUT` trong "Rời phòng, đăng xuất". Thử bằng `nc` với `--nc`: gõ sai số field, escape
lạ `\x`, dòng dài hơn 4096 byte.

### Huy: trong phòng đấu giá (khoảng 1.070 dòng)

**Dòng điểm:** Kiểm soát truy cập phòng 1, Vào phòng 2, Trả giá 2, Mua ngay 1, Cảnh báo 30
giây và gia hạn 2. Nâng cao: cả phòng nhận đủ event (v1.1).

**Đọc theo thứ tự:** `room.c` (`room_cmd_join` là chỗ quyết định gửi bù hay gửi ảnh
chụp) → `auction.c` (`floor_item`, `auction_cmd_bid`, `close_item`, `start_next`,
`auction_tick`) → `event.c` → `storage.c`.

**Phải tự giải thích được:**
- Ai được làm gì trong phòng: `E_PERMISSION`, `E_IN_ROOM`, `E_NOT_IN_ROOM`
  (`PROTOCOL.md` mục 13), kể cả các chỗ kiểm tra nằm trong `lobby.c` và `item.c`.
- Thứ tự kiểm tra lỗi của `BID` và vì sao (`PROTOCOL.md` mục 7).
- Luật gia hạn: `deadline - now <= 30` thì `deadline = now + 30` và `warned = 1`.
- P12: lượt giá đến sau deadline thì chốt món trước rồi mới trả `E_ITEM_CLOSED`.
- "Chốt trước, báo sau": mỗi chỗ đổi dữ liệu đều gọi `storage_save_*` trước `event_commit`.
- Luồng gửi lại: `event_commit` đặt `retry_at`, `event_on_ack` xóa, `event_tick` gửi lại
  hoặc đóng kết nối.
- Vì sao ghi `.tmp` rồi `rename()`.
- `EVT_USER_JOINED` gửi cho cả người vừa vào (v1.1), còn `EVT_USER_LEFT` thì không.

**Tự kiểm tra:** phần "Phòng" (`JOIN_ROOM`), "Đấu giá", "v1.1", "Mua ngay, món kế
tiếp, kết thúc", "Tắt server và bật lại", phần `LEAVE_ROOM` trong "Rời phòng, đăng xuất",
và `python3 tests/oap_test.py --slow` cho đồng hồ 30 giây.

### Hòa: sảnh, vật phẩm và giao diện (khoảng 1.440 dòng)

**Dòng điểm:** Tạo phòng 1, Liệt kê phòng 1, Tạo vật phẩm 2, Xóa vật phẩm 1, GUI 3.
Nâng cao: client tự nối lại khi rớt mạng.

**Đọc theo thứ tự:** `protocol.py` → `net.py` (`_serve`, `_on_event`, `_on_response`)
→ `main_window.py` → `lobby_page.py` → `room_page.py` → `lobby.c` → `item.c`.

**Phải tự giải thích được:**
- Vì sao chỉ luồng mạng ghi socket, và GUI nhận dữ liệu qua `Signal`.
- Luật P6: chỉ gửi request kế tiếp khi request trước đã có response (`inflight`).
- Bảng xử lý event có số: đúng lượt thì áp dụng, trùng thì bỏ qua, hụt số thì ACK lại số cuối.
- Mất kết nối thì `resume_seq()` và `_relogin()` vào lại phòng thế nào.
- Đồng hồ đếm ngược dùng `time.monotonic()` và trừ nửa RTT (`deadline_from`).
- P9: người tạo phòng tự vào phòng luôn. Chỉ chủ phòng được thêm, xóa món, và chỉ khi
  phòng còn `WAITING`.

**Tự kiểm tra:** phần "Phòng" (`CREATE_ROOM`, `LIST_ROOMS`) và "Vật phẩm" của test. Mở 3
cửa sổ client, chạy trọn một phiên. Tắt Wi-Fi hoặc tắt server giữa chừng rồi bật lại:
client phải tự nối lại, vào lại phòng, giá hiện đúng.

---

## 4. Còn thiếu, có thể làm thêm

| Việc | Người làm | Ghi chú |
|---|---|---|
| ~~Chat trong phòng~~ | Hòa | Xong ở v1.2: `chat.c`, khung chat trong `room_page.py`. Đọc `PROTOCOL.md` mục 10.1 |
| ~~Auto-bid~~ | Huy | Xong ở v1.2: `autobid.c`. Phải tự giải thích được thuật toán nén chuỗi trả giá (`autobid_resolve`, `PROTOCOL.md` mục 10.2 luật 4) |
| ~~Nút làm mới thời gian~~ | Hòa, Huy | Xong ở v1.2: `TIME_LEFT` (`auction.c`) và `refresh_time()` (`room_page.py`) |
| ~~Cảnh báo mạng trễ~~ | Hòa | Xong ở v1.2: `netmonitor.py`, `toasts.py`. Test: `tests/test_client_logic.py` |
| Tìm theo khung giờ | Minh | P14: chốt một cách hiểu trong `PROTOCOL.md` mục 14 trước |
| Hạn chót đấu giá dùng `CLOCK_MONOTONIC` | Huy | Để chỉnh giờ hệ thống không làm đồng hồ nhảy |
| Cảnh báo bằng âm thanh khi còn 30 giây | Hòa | Chỉ phía client |

**Lưu ý khi demo:** tên đăng nhập phải từ 3 ký tự. Ví dụ trong `PROTOCOL.md` mục 12 dùng
`an` (2 ký tự) nên sẽ bị `E_INVALID`; khi demo hãy dùng `anh`, `binh`, `chi`.
