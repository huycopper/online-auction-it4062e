# Kế hoạch v1.2: chat, auto-bid, nút làm mới thời gian, cảnh báo mạng trễ

Tài liệu này là **bản giao việc cho người (hoặc agent) code**. Đọc hết trước khi sửa dòng
nào. Mọi quyết định thiết kế đã chốt ở đây; chỗ nào tài liệu chưa nói thì làm theo
`PROTOCOL.md` v1.1, `DATA_MODEL.md` v1.1 và quy ước ở `README.md` mục 6–9.

Nền: nhánh `huy/v1.1-code`, commit `277ecd5`. 15/15 chức năng lõi đã chạy, có ACK, gửi lại,
gửi bù (v1.1). Slide Checkpoint 2 hứa ba việc "Planned next": **Chat in the room**,
**Auto-bid**, **Refresh button**. Thêm việc thứ tư: **popup cảnh báo mạng trễ**.

---

## 0. Quy tắc làm việc (bắt buộc)

1. **Tài liệu trước, code sau** (`PROTOCOL.md` mục 0). Giai đoạn 1 chỉ sửa `docs/`.
2. Nhánh mới `huy/v1.2-features` tách từ `huy/v1.1-code`. Commit nhỏ, message dạng
   `<phạm vi>: <mô tả>` (`server/chat: ...`, `client: ...`, `docs: ...`, `tests: ...`).
3. Server: C11 + POSIX, **0 warning** với `make` và `make SANITIZE=1`, không `sleep()` /
   blocking trong vòng `select()`, `snprintf` thay `sprintf`, tiền là `money_t`, hàm ngoài
   file có tiền tố module, hàm nội bộ `static`, mỗi module một cặp `.c/.h` có include guard,
   thụt 4 dấu cách, dòng ≤ 100 ký tự.
4. Client: chỉ module `socket` chuẩn + `QThread`. **Không** `QTcpSocket`/`websockets`.
   Chỉ luồng GUI chạm widget; luồng mạng nói chuyện qua `Signal`. Có type hint, PEP 8.
5. Không phá test cũ: `python3 tests/oap_test.py --slow` phải vẫn "Tất cả đều PASS".
6. **Không đổi format của bất kỳ message v1.1 nào.** v1.2 chỉ *thêm* lệnh, event, mã lỗi.
   (Ví dụ: không thêm field vào `EVT_NEW_BID`, vì client và test đọc `<seconds_left>` ở
   field cuối.)

---

## 0.1 Chênh lệch giữa plan và code đã làm (đọc trước)

- `NetworkMonitor` nằm ở `client/auction_client/netmonitor.py` (thuần Python, test được) và
  `ToastHost` ở `toasts.py`, thay vì cùng một file `alerts.py`: file có `import PySide6` thì
  không import được khi test không có GUI.
- `--fake-delay-ms` chỉ làm chậm **request** (kể cả PING), không làm chậm `ACK`. Nhờ vậy trễ
  ≥ 3000 ms không khiến server đóng kết nối vì thiếu ACK.
- Luật hòa trần của auto-bid: người đang dẫn thắng (đã đối chiếu với mô phỏng từng bước
  +10.000 trên 200.000 ca ngẫu nhiên; chỉ lệch ở 3 ca hòa ba người cùng trần).
- Không làm `check_invariants()` (mục 4.5, "nên"): để dành khi có thời gian.

## 1. Dựng môi trường (làm một lần)

Máy Windows hiện **chưa có WSL và chưa có Python** (lệnh `python` chỉ là stub của Store).

```powershell
# PowerShell chạy quyền Administrator, xong phải khởi động lại máy
wsl --install -d Ubuntu-24.04
# Python cho client trên Windows
winget install --id Python.Python.3.12 -e
```

Trong Ubuntu (WSL):

```bash
sudo apt update && sudo apt install -y build-essential netcat-openbsd python3
cd /mnt/c/Users/<user>/projects/online-auction-it4062e
make -C server && make -C server SANITIZE=1
python3 tests/oap_test.py          # phải PASS trước khi sửa gì
```

Client trên Windows: `cd client; python -m venv .venv; .venv\Scripts\pip install -r requirements.txt`.

---

## 2. Thứ tự giai đoạn

| GĐ | Nội dung | Điều kiện xong |
|---|---|---|
| 1 | `PROTOCOL.md` → v1.2, `DATA_MODEL.md` → v1.2, `README.md` | Mục 3 dưới đây đã chép vào tài liệu, có changelog |
| 2 | Server `TIME_LEFT` | test mục 8.1 pass |
| 3 | Server `chat.c` | test mục 8.2 pass, log không chứa nội dung chat |
| 4 | Server `autobid.c` + refactor `auction.c` | test mục 8.3 pass với đúng các con số |
| 5 | Client tầng mạng (`net.py`) + `alerts.py` | unit test mục 8.5 pass |
| 6 | Client giao diện phòng: nút làm mới, chat, auto-bid, popup | checklist mục 8.6 |
| 7 | Dọn dẹp, tài liệu, kịch bản demo | mục 9 |

Mỗi giai đoạn: build 0 warning → chạy toàn bộ test → commit.

---

## 3. Đặc tả protocol v1.2 (chép vào `PROTOCOL.md`)

### 3.1 Mã lỗi mới (thêm vào bảng mục 2)

| Code | Ý nghĩa |
|---|---|
| `E_RATE_LIMIT` | Gửi chat quá nhanh |
| `E_AUTO_MAX` | Trần auto-bid không được ≥ giá mua ngay |

### 3.2 Giới hạn mới (thêm vào mục 3)

| Giá trị | Giới hạn |
|---|---|
| `text` của `CHAT` | 1–500 byte UTF-8 sau khi bỏ escape; không được chỉ gồm khoảng trắng; không chứa ký tự điều khiển < 0x20 trừ `\n` |
| `max_amount` của `AUTO_BID` | 1 … 10¹² |

### 3.3 Làm mới thời gian (mục 7, việc "Refresh button")

```
C → S : TIME_LEFT
S → C : OK_TIME_LEFT|<room_id>|<item_id>|<seconds_left>|<ms_left>|<current_price>|<leader>
      | ERR|E_NOT_IN_ROOM|You are not in a room
      | ERR|E_ROOM_STATE|Auction is not running
```

- Áp dụng cho phòng client đang ở. Phòng không `RUNNING` hoặc không có món `ACTIVE`
  → `E_ROOM_STATE`.
- `<seconds_left>` giống trong event: `max(0, deadline - now)`, số nguyên.
  `<ms_left>` = `max(0, deadline*1000 - now_ms)` với `now_ms` lấy từ
  `clock_gettime(CLOCK_REALTIME)`, để client chỉnh đồng hồ chính xác tới mili giây.
- `<current_price>`, `<leader>` (`-` nếu chưa có) giúp client tự kiểm tra mình có bị lệch.
- **Không** đóng món trong lệnh này kể cả khi đã quá giờ: trả `0`, vòng `auction_tick()`
  ngay sau đó sẽ đóng món và gửi event như thường.
- Không gây event, không ghi file. Ghi log như mọi request.

### 3.4 Chat trong phòng (mục 10 mới)

```
C → S : CHAT|<text>
S → C : OK_CHAT
      | ERR|E_INVALID|Chat text must be 1-500 bytes
      | ERR|E_NOT_IN_ROOM|You are not in a room
      | ERR|E_RATE_LIMIT|Too many messages, slow down
        → broadcast EVT_CHAT cho cả phòng, kể cả người gửi

EVT_CHAT|<ev_seq>|<room_id>|<username>|<sent_at>|<text>
```

- `EVT_CHAT` là **event của phòng**: có `<ev_seq>`, vào ring buffer, được `ACK`, gửi lại,
  gửi bù như mọi event ở mục 8. Không có `<seconds_left>` (`has_secs = 0`).
- `<sent_at>`: Unix timestamp theo giờ server. `<text>` là field **cuối**.
- Chat được ở mọi trạng thái phòng (`WAITING`, `RUNNING`, `FINISHED` nếu còn ở trong phòng).
  Chủ phòng chat được.
- Thứ tự: `OK_CHAT` → `EVT_CHAT` (luật P6).
- **Chống spam:** mỗi kết nối tối đa `CHAT_BURST = 5` tin trong `CHAT_WINDOW = 10` giây.
  Quá thì `E_RATE_LIMIT`, tin đó không được gửi.
- **Lịch sử chat khi vào phòng:** server giữ `CHAT_HISTORY = 20` tin gần nhất của mỗi
  phòng trong RAM. Khi `JOIN_ROOM` có `<replay> = 0`, sau ảnh chụp `EVT_ITEM_START|0|...`
  (nếu có), server gửi riêng người vừa vào các tin đó dưới dạng `EVT_CHAT|0|...`, cũ trước
  mới sau. `ev_seq = 0`: ảnh chụp, không thuộc dãy số, không `ACK` (đúng luật hiện có).
  Khi `<replay> = 1` thì không gửi, vì tin lỡ đã nằm trong phần gửi bù.
  Thứ tự đầy đủ: `OK_JOINED` → (gửi bù) hoặc (ảnh chụp món + lịch sử chat) → `EVT_USER_JOINED`.
- Người tạo phòng (`CREATE_ROOM`) không cần lịch sử (phòng mới, rỗng).
- **Không ghi nội dung chat vào log** (`DATA_MODEL.md` mục 8). Log chỉ ghi `CHAT len=<n>`.
- Chat không lưu xuống file.

### 3.5 Auto-bid (mục 10 mới)

```
C → S : AUTO_BID|<item_id>|<max_amount>
S → C : OK_AUTO_BID|<item_id>|<max_amount>
      | ERR|E_NOT_IN_ROOM|You are not in a room
      | ERR|E_ROOM_STATE|Auction is not running
      | ERR|E_ITEM_CLOSED|Item is no longer on the floor
      | ERR|E_PERMISSION|Room owner cannot bid
      | ERR|E_BID_TOO_LOW|Auto-bid limit must be at least <price + 10000>
      | ERR|E_AUTO_MAX|Auto-bid limit must be below the buy-now price <buynow>
        → nếu người đặt không đang dẫn: server trả giá hộ ngay (EVT_NEW_BID...)

C → S : AUTO_BID_CANCEL|<item_id>
S → C : OK_AUTO_BID_CANCEL|<item_id>
      | ERR|E_NOT_FOUND|No auto-bid for this item

C → S : AUTO_BID_STATUS|<item_id>
S → C : OK_AUTO_BID_STATUS|<item_id>|<max_amount>       (0 = không có auto-bid)
```

Thứ tự kiểm tra lỗi của `AUTO_BID`: `E_INVALID` (parse số) → `E_NOT_IN_ROOM` →
`E_ROOM_STATE` → `E_ITEM_CLOSED` (kể cả luật P12: quá deadline thì đóng món rồi báo lỗi,
dùng lại `floor_item()`) → `E_PERMISSION` → `E_BID_TOO_LOW` (`max_amount < price + 10000`)
→ `E_AUTO_MAX` (`buynow_price > 0` và `max_amount ≥ buynow_price`).

`AUTO_BID_CANCEL` và `AUTO_BID_STATUS` không cần đang ở trong phòng (chỉ cần đăng nhập).

**Luật:**

1. Auto-bid gắn với **(username, item_id)**, chỉ đặt được cho món đang `ACTIVE` của phòng
   mình đang ở. Đặt lại thì thay trần cũ (tăng hay giảm đều được, vẫn qua các kiểm tra trên).
   Người đang dẫn giá được đặt (chỉ ghi nhận, không tự trả giá cho chính mình).
2. **Auto-bid không bao giờ mua ngay**: trần luôn < `buynow_price` (`E_AUTO_MAX`). Muốn
   trả ≥ giá mua ngay thì bấm Mua ngay.
3. Ý nghĩa: "khi tôi không dẫn giá, server trả hộ `giá hiện tại + 10000`, lần lượt, cho
   tới khi chạm trần". Mọi lượt trả hộ đều là lượt `BID` hợp lệ: ≥ giá hiện tại + 10000,
   ghi `bids.txt` (kind `AUTO`), tính gia hạn 30 giây, broadcast `EVT_NEW_BID` như thường.
   Nên tiêu chí "minimum 10,000 VND higher" luôn đúng.
4. **Nén chuỗi trả giá qua lại** (mục 4.3): hai auto-bid đấu nhau không sinh ra hàng chục
   event 10000 một, mà server tính thẳng kết quả của chuỗi lượt "+10000 luân phiên" và chỉ
   phát **1 hoặc 2** `EVT_NEW_BID` cuối cùng mỗi vòng. Kết quả giống hệt khi chạy từng bước.
5. Kích hoạt: ngay sau mỗi lượt giá hợp lệ (tay hoặc tự động) và ngay sau `OK_AUTO_BID`.
   Không có kích hoạt theo đồng hồ.
6. Auto-bid **vẫn chạy khi người đặt mất kết nối** (giống lượt giá đã trả vẫn có hiệu lực,
   mục 11). Bị xóa khi: `AUTO_BID_CANCEL`; người đặt gửi `LEAVE_ROOM` (ý định rời rõ ràng;
   mất kết nối hay `LOGOUT` thì **không** xóa); món đóng (bán, mua ngay, không bán được);
   bị vượt quá trần (người khác dẫn với giá mà `price + 10000 > max`).
7. **Không có event riêng báo "auto-bid đã hết"** (đóng mục `EVT_OUTBID` ở mục 14 theo
   phương án B). Client tự suy ra từ `EVT_NEW_BID`: món của mình, người dẫn không phải mình,
   `price + 10000 > trần` của mình → auto-bid đã dừng. Sau khi kết nối lại, client hỏi
   `AUTO_BID_STATUS`.
8. Auto-bid chỉ nằm trong RAM. Server khởi động lại thì phòng đang chạy đã `FINISHED`
   (mục 11), nên không cần lưu.
9. Thứ tự message: `OK_BID` (hoặc `OK_AUTO_BID`) → `EVT_NEW_BID` của lượt tay
   (→ `EVT_TIME_EXTENDED`) → các `EVT_NEW_BID` trả hộ (mỗi cái có thể kèm
   `EVT_TIME_EXTENDED`).

### 3.6 Bảng event, mục 13, 14, 15

- Thêm `EVT_CHAT` vào bảng mục 8 (gửi cho cả phòng, kể cả người gửi; `ev_seq = 0` khi là
  lịch sử gửi riêng người vừa vào).
- Mục 13 "Nâng cao": thêm chat, auto-bid, `TIME_LEFT`, cảnh báo mạng trễ phía client.
- Mục 14: đóng dòng "luật chat và auto-bid" và dòng `EVT_OUTBID` (chọn phương án B).
- Mục 15: changelog v1.2 liệt kê mọi thay đổi ở mục 3 này.
- Hằng số `EVENT_RING` nâng từ 64 lên **256** (chat làm phòng sinh nhiều event hơn; tài liệu
  v1.1 đã ghi "ít nhất 64", nên không đổi hợp đồng). Cập nhật cả `DATA_MODEL.md` mục 1.

---

## 4. Server

### 4.1 `model.h`

```c
#define EVENT_RING     256
#define MAX_CHAT       500      /* byte */
#define CHAT_HISTORY   20
#define CHAT_BURST     5
#define CHAT_WINDOW    10       /* giây */
#define MAX_AUTOBIDS   2000
#define MAX_FIELDS     16       /* giữ nguyên */

typedef struct {
    char   user[MAX_USERNAME + 1];
    time_t ts;
    char   text[MAX_CHAT + 1];
} chat_msg_t;

/* room_t thêm (RAM) */
    chat_msg_t chat[CHAT_HISTORY];   /* vòng tròn */
    int        chat_count;           /* tổng số tin đã nhận, chat[k % CHAT_HISTORY] */

/* client_t thêm (RAM) */
    time_t chat_ts[CHAT_BURST];      /* thời điểm 5 tin gần nhất, vòng tròn */
    int    chat_idx;
```

`autobid_t` đặt trong `autobid.c` (không cần lộ ra `model.h`):

```c
typedef struct {
    int     item_id;                 /* 0 = ô trống */
    char    user[MAX_USERNAME + 1];
    money_t max;
    long    order;                   /* tăng dần theo lúc đặt, để phân xử hòa */
} autobid_t;
```

Cập nhật `DATA_MODEL.md` mục 1, 2 (struct mới), mục 4 (`bids.txt` kind thêm `AUTO`),
mục 8 (log `CHAT len=n`, log lượt trả hộ), mục 9 (bất biến mới: mỗi (user, item) có tối đa
một auto-bid; trần < buynow nếu có buynow; không auto-bid của chủ phòng), mục 11 changelog.

### 4.2 `TIME_LEFT` (trong `auction.c`)

- `void auction_cmd_time_left(int ci, char **f, int nf);` khai báo ở `auction.h`.
- Dòng bảng lệnh: `{ "TIME_LEFT", 1, 1, auction_cmd_time_left }`.
- Lấy `now_ms` bằng `clock_gettime(CLOCK_REALTIME, &ts)`; `ms_left = deadline*1000LL - now_ms`,
  kẹp về ≥ 0. `seconds_left = auction_seconds_left(item_id, time(NULL))`.

### 4.3 `chat.c` / `chat.h` (người phụ trách: Hòa, theo README)

```c
void chat_cmd_send(int ci, char **f, int nf);     /* CHAT|<text> */
void chat_send_history(int ci, int ri);           /* EVT_CHAT|0|... gửi riêng, cũ trước */
```

- Kiểm tra theo thứ tự: độ dài 1..`MAX_CHAT`, không toàn khoảng trắng, không có ký tự
  < 0x20 trừ `\n` → `E_INVALID`; `!room_id` → `E_NOT_IN_ROOM`; rate limit → `E_RATE_LIMIT`.
- Rate limit: ô `chat_ts[chat_idx]` là tin thứ 5 trước đó; nếu khác 0 và
  `now - chat_ts[chat_idx] < CHAT_WINDOW` → từ chối. Ngược lại ghi `now` vào ô đó,
  `chat_idx = (chat_idx + 1) % CHAT_BURST`.
- Lưu vào `room.chat[chat_count % CHAT_HISTORY]`, `chat_count++`.
- `reply(OK_CHAT)` rồi `event_begin(&l, ri, "EVT_CHAT")`, `line_str(user)`, `line_int(ts)`,
  `line_str(text)`, `event_commit(ri, &l, 0, 0)`.
- `chat_send_history`: duyệt từ `max(0, chat_count - CHAT_HISTORY)` tới `chat_count - 1`,
  ghép `EVT_CHAT|0|<room>|<user>|<ts>|<text>` bằng `line_begin/line_int/line_str`, `net_send`.
- `room.c` `room_cmd_join`: trong nhánh `!replay`, sau `auction_send_snapshot` (nếu có) gọi
  `chat_send_history(ci, ri)` — kể cả phòng `WAITING`.
- `dispatch.c` `summary()`: với `CHAT` không ghi field 1, mà ghi ` len=<strlen(f[1])>`.
  (Giống cách đã ẩn mật khẩu.)
- `room_t` được `memset` 0 khi tạo phòng (`lobby.c`) và khi load (`storage.c` chỉ gán vài
  field — kiểm tra lại: `rooms[]` là biến toàn cục nên mặc định 0, ổn; nhưng `load_room` không
  memset, nên thêm `memset(r, 0, sizeof *r)` ở đầu cho chắc).

### 4.4 `autobid.c` / `autobid.h` + refactor `auction.c` (Huy)

**Refactor trước** (không đổi hành vi, test cũ phải pass):

```c
/* auction.c: tách phần thân của auction_cmd_bid thành */
static void apply_bid(int ri, int ii, const char *user, money_t amount, time_t now,
                      const char *kind);   /* "BID" hoặc "AUTO" */
```

`apply_bid` làm đúng những gì `auction_cmd_bid` đang làm sau phần kiểm tra: đặt
`price/leader`, `storage_append_bid(now, id, user, amount, kind)`, gia hạn nếu
`deadline - now <= EXTEND_SECONDS`, `EVT_NEW_BID` rồi `EVT_TIME_EXTENDED` nếu gia hạn, log.
`auction_cmd_bid` gửi `OK_BID` trước rồi gọi `apply_bid(..., "BID")`, rồi
`autobid_resolve(ri, ii, now)`. Lộ `apply_bid` cho `autobid.c` qua `auction.h` với tên
`auction_apply_bid`. Cũng lộ `floor_item` thành `auction_floor_item` để `AUTO_BID` dùng lại.

Gọi `autobid_clear_item(item_id)` trong `close_item()` và `sell_now()` (trước khi
`start_next`).

**API `autobid.h`:**

```c
void autobid_cmd_set(int ci, char **f, int nf);      /* AUTO_BID */
void autobid_cmd_cancel(int ci, char **f, int nf);   /* AUTO_BID_CANCEL */
void autobid_cmd_status(int ci, char **f, int nf);   /* AUTO_BID_STATUS */
void autobid_resolve(int ri, int ii, time_t now);    /* gọi sau mỗi lượt giá hợp lệ */
void autobid_clear_item(int item_id);
void autobid_clear_user_room(const char *user, int room_id);   /* LEAVE_ROOM */
```

Bảng lệnh: `AUTO_BID` 3 field, `AUTO_BID_CANCEL` 2, `AUTO_BID_STATUS` 2, đều `need_auth = 1`.
`room_cmd_leave` gọi `autobid_clear_user_room` **trước** `room_leave`. (`room_leave` còn được
gọi từ `auth_session_end` khi mất kết nối/LOGOUT — ở đó **không** xóa.)

**`autobid_cmd_set`**: parse (`item_id` 1..INT_MAX, `max` 1..`MAX_PRICE`, sai → `E_INVALID`),
`auction_floor_item()` (lo `E_NOT_IN_ROOM`, `E_ROOM_STATE`, `E_ITEM_CLOSED`, P12),
chủ phòng → `E_PERMISSION`, `max < price + MIN_INCREMENT` → `E_BID_TOO_LOW` (message có số),
`buynow > 0 && max >= buynow` → `E_AUTO_MAX`. Tìm ô của (user, item): có thì cập nhật `max`
(giữ `order`), không thì lấy ô trống, `order = ++counter`; hết ô → `E_INTERNAL|Server is full`.
`reply(OK_AUTO_BID|item|max)` rồi `autobid_resolve(ri, ii, now)`.

**`autobid_resolve` — thuật toán nén (đây là phần quan trọng nhất, làm đúng từng dòng):**

```
INC = MIN_INCREMENT
lặp (tối đa MAX_AUTOBIDS vòng, để chắc chắn dừng):
    it = items[ii]; nếu it->status != ITEM_ACTIVE: dừng
    P = it->price;  L = it->leader ("" nếu chưa ai dẫn)
    owner = rooms[ri].owner

    # dọn auto-bid đã bị vượt trần
    với mỗi ô của món này: nếu user != L và max < P + INC: xóa ô (log "autobid exhausted")

    # người thách đấu: không phải L, không phải chủ phòng, max >= P + INC
    Y = ô có max lớn nhất; hòa thì order nhỏ hơn (đặt sớm hơn) thắng
    nếu không có Y: dừng

    x = (L có ô auto-bid) ? ô_L.max : P        # L không có auto-bid thì không đáp trả
    y = Y.max
    n = (x - P) / INC   → kx = n nếu n chẵn, n - 1 nếu n lẻ     (kx >= 0, số chẵn)
    m = (y - P) / INC   → ky = m nếu m lẻ,  m - 1 nếu m chẵn    (ky >= 1, số lẻ)

    # Chuỗi từng bước: Y trả P+1*INC, L trả P+2*INC, Y trả P+3*INC, ...
    # Y trả được các bước lẻ <= ky, L trả được các bước chẵn <= kx.
    nếu ky > kx:     # L hết trần trước: Y thắng ở bước kx + 1
        auction_apply_bid(ri, ii, Y.user, P + (kx + 1) * INC, now, "AUTO")
    ngược lại:       # Y hết trần trước: L thắng ở bước ky + 1
        auction_apply_bid(ri, ii, Y.user, P + ky * INC,       now, "AUTO")
        auction_apply_bid(ri, ii, L,      P + (ky + 1) * INC, now, "AUTO")
```

Ghi chú cho người code:
- Mỗi vòng giá tăng ngặt nên vòng lặp chắc chắn dừng. Lượt trả hộ nào cũng
  ≥ giá ngay trước nó + 10000, và không ai tự trả giá đè lên chính mình (khi Y thắng chỉ phát
  một lượt của Y; khi L thắng thì Y trả trước, L trả sau).
- Không có trường hợp nào lượt trả hộ chạm `buynow_price`, vì trần < buynow.
- `L == ""` (chưa ai trả): `x = P`, `kx = 0`, Y trả đúng `P + INC` = giá khởi điểm + 10000.
  Đúng luật "lượt đầu ≥ start_price + 10000".
- Chủ phòng không bao giờ có ô (bị chặn ở `E_PERMISSION`), nhưng vẫn lọc `user != owner`
  cho chắc.
- Nếu `apply_bid` gia hạn đồng hồ thì vẫn tiếp tục vòng lặp bình thường.
- Log mỗi lượt trả hộ: `room=%d item=%d autobid by=%s amount=%lld`.

**`autobid_cmd_cancel`**: parse, tìm ô (user, item) → không có thì `E_NOT_FOUND`; xóa,
`OK_AUTO_BID_CANCEL|item`. **`autobid_cmd_status`**: parse, trả `max` hoặc `0`.

### 4.5 Kiểm tra server

- `make` và `make SANITIZE=1`: 0 warning.
- Tự kiểm bằng `nc` theo README (server chạy `--nc`), từng mã lỗi của từng lệnh mới.
- Nên thêm `#ifdef DEBUG_INVARIANTS` một hàm `check_invariants()` (DATA_MODEL mục 9) gọi cuối
  `dispatch_line` và `auction_tick`, bật bằng `make CFLAGS+=-DDEBUG_INVARIANTS` khi chạy test.
  Thêm bất biến auto-bid ở 4.1.

---

## 5. Client: tầng mạng và cảnh báo

### 5.1 `protocol.py`

Không cần đổi (`MULTI_LINE` giữ nguyên; các response mới đều một dòng). Thêm hằng số
`MIN_INCREMENT = 10000`, `MAX_CHAT_BYTES = 500` vào `models.py`.

### 5.2 `net.py`

1. **Signal mới**
   - `stalled = Signal(float)`: request đang chờ quá `STALL_WARN = 3.0` giây mà chưa có
     response. Phát **một lần** cho mỗi request (đánh dấu trong `inflight`).
   - `link_issue = Signal(str)`: nhận event trùng (`seq <= last_seq`) hoặc hụt số
     (`seq > last_seq + 1`). Đây là dấu hiệu server đang phải gửi lại → mạng mất gói. Truyền
     `"duplicate"` hoặc `"gap"`. Không phát cho ảnh chụp `seq = 0`.
2. **Đo ping thường xuyên hơn khi đang ở phòng**: khoảng PING là `PING_INTERVAL = 10` khi
   ở sảnh, `PING_IN_ROOM = 5` khi `self.room_id != 0`. Lý do: RTT chỉ được đo khi có response;
   người ngồi xem đấu giá không gửi gì thì RTT cũ tới 10 giây. Ghi chú trade-off: một `BID`
   bấm đúng lúc PING đang bay phải chờ thêm tối đa 1 RTT (luật P6), chấp nhận được.
3. **Giả lập mạng chậm để demo**: thuộc tính `fake_delay: float` (giây). Trong `send()` của
   `_serve`, nếu `fake_delay > 0` thì `time.sleep(fake_delay)` **trong luồng mạng** trước
   `sendall` (không bao giờ trong luồng GUI). Bật bằng `--fake-delay-ms` (5.4). Ghi rõ trong
   docstring: chỉ để demo; trễ ≥ 3000 ms sẽ khiến server gửi lại event (đúng, và cũng là thứ
   để demo).
4. `rtt_changed` giữ nguyên (RTT làm mượt). Thêm `rtt_sample = Signal(float)` nếu cần RTT
   thô — không bắt buộc.

### 5.3 `alerts.py` (mới)

Hai lớp tách bạch, để phần quyết định test được mà không cần Qt:

```python
class NetworkMonitor:          # thuần Python, không import PySide6
    """Nhận số đo, quyết định khi nào báo. Gọi self.notify(key, level, title, text)."""
    def __init__(self, notify: Callable[[str, str, str, str], None],
                 clock: Callable[[], float] = time.monotonic) -> None: ...
    def on_rtt(self, rtt: float) -> None: ...
    def on_tick(self, seconds_left: float | None, can_bid: bool, rtt: float) -> None: ...
    def on_stalled(self, waited: float) -> None: ...
    def on_link_issue(self, kind: str) -> None: ...
    def on_disconnected(self, reason: str) -> None: ...
    def on_connected(self) -> None: ...
    def on_new_item(self) -> None: ...   # mở lại cảnh báo "trả giá có thể trễ" cho món mới
```

Luật báo (hằng số đặt đầu file):

| Key | Điều kiện | Mức | Nội dung (tiếng Việt) | Chống lặp |
|---|---|---|---|---|
| `rtt` | RTT ≥ `RTT_WARN = 1.0` s (≥ `RTT_SEVERE = 2.0` s thì mức `error`) | warn/error | "Mạng của bạn đang trễ khoảng N ms. Lượt trả giá có thể tới server chậm." | Trễ (hysteresis): chỉ báo lại sau khi RTT đã xuống < 70% ngưỡng, và cách lần trước ≥ `COOLDOWN = 30` s |
| `late` | Đang ở phòng, có món, được trả giá, `0 < seconds_left ≤ 30` và `seconds_left < rtt/2 + LATE_MARGIN (0.5 s)` hoặc (`seconds_left ≤ 10` và `rtt ≥ 0.5`) | error | "Còn X giây nhưng mạng trễ Y ms: lượt trả giá bây giờ có thể tới sau khi hết giờ." | Một lần mỗi món; mở lại khi `on_new_item()` hoặc khi đồng hồ được gia hạn lên > 30 s rồi lại tụt |
| `stall` | `on_stalled(waited)` | warn | "Server chưa phản hồi sau N giây. Mạng có thể đang chập chờn…" | Cooldown 15 s |
| `loss` | ≥ 2 `link_issue` trong 10 s | warn | "Phát hiện sự kiện bị gửi lại: mạng đang mất gói. Dữ liệu vẫn đầy đủ nhờ cơ chế ACK." | Cooldown 30 s |
| `conn` | `on_disconnected` | error, **dính** (không tự ẩn) | "Mất kết nối. Đang kết nối lại…" | Cập nhật tại chỗ, không chồng |
| `conn` | `on_connected` sau khi đã từng mất | ok | "Đã kết nối lại." | Thay toast `conn` lỗi, tự ẩn |

```python
class ToastHost(QWidget):     # Qt, con của MainWindow, đè lên góc trên phải
    def show_toast(self, key: str, level: str, title: str, text: str,
                   sticky: bool = False, timeout_ms: int = 6000) -> None: ...
    def hide_toast(self, key: str) -> None: ...
```

- Toast **không modal** (`QFrame` con của cửa sổ chính, `raise_()`), không chặn bàn phím, nên
  không làm lỡ lượt trả giá. **Không dùng `QMessageBox.exec()`** cho cảnh báo mạng.
- Cùng `key` thì cập nhật nội dung toast đang hiện thay vì mở cái mới. Tối đa 3 toast chồng
  dọc. Nút "×" đóng. Màu: ok `#0f766e`, warn `#b45309`, error `#b42318`, chữ trắng, bo góc,
  có bóng (`QGraphicsDropShadowEffect`). Đặt lại vị trí trong `resizeEvent` của MainWindow.
- Thêm `QApplication.beep()` cho mức `error` của key `late` (tùy chọn, bật mặc định).

### 5.4 `__main__.py`

Thêm `--fake-delay-ms` (int, mặc định 0) → `window.net.fake_delay = ms / 1000`.

---

## 6. Client: giao diện

### 6.1 `main_window.py`

- Tạo `ToastHost` và `NetworkMonitor(notify=self.toasts.show_toast)`.
- Nối: `net.rtt_changed` → `monitor.on_rtt`; `net.stalled` → `monitor.on_stalled`;
  `net.link_issue` → `monitor.on_link_issue`; `_on_connected/_on_disconnected` → monitor.
- `ping_label` đổi màu theo RTT: < 300 ms xanh, < 1000 ms cam, còn lại đỏ (`setStyleSheet`).
- Tên nhóm: đổi "nhóm 04" thành **"nhóm 05"** ở `main_window.py`, `__init__.py`, comment
  `server/src/main.c` (README ghi Nhóm 05).
- `_on_event`: chuyển `EVT_CHAT` cho `room_page.handle_event` như các event khác (đã có sẵn
  nhánh `else`).
- Phím tắt `F5` → `room_page.refresh_time()` khi đang ở trang phòng.

### 6.2 `room_page.py` — bố cục mới

```
┌ Đầu trang: tên phòng · chủ · trạng thái · số người        [Kết quả phòng] [Rời phòng] ┐
├──────────── trái (3) ─────────────────────┬──────────── phải (2) ───────────────────────┤
│ Vật phẩm đang đấu                          │ QSplitter dọc                               │
│  tên, mô tả                                │  ├ Hàng đợi (bảng) + [Làm mới hàng đợi]     │
│  Giá hiện tại   Còn lại 28 giây [⟳ Làm mới]│  ├ Chat (QTextBrowser + ô nhập + [Gửi])     │
│  Người dẫn      "Server: còn 28 s · lệch…" │  └ Hộp chủ phòng (chỉ khi WAITING)          │
│  Khởi điểm      Mua ngay                   │                                             │
│  [số tiền] [Trả giá] [Mua ngay]            │                                             │
│  Tự động tới tối đa [____] [Bật] [Hủy]     │                                             │
│  trạng thái auto-bid                       │                                             │
│ Diễn biến (log)                            │                                             │
└────────────────────────────────────────────┴─────────────────────────────────────────────┘
```

### 6.3 Nút làm mới thời gian

- `QPushButton("⟳ Làm mới thời gian")` cạnh đồng hồ, tooltip "Hỏi server số giây còn lại (F5)".
  Bật khi có món trên sàn. Khi đang chờ thì tắt nút và đổi chữ "Đang hỏi…" (chống bấm dồn).
- `refresh_time()`: `t0 = time.monotonic()`; gửi `["TIME_LEFT"]`. Khi có response:
  - `rtt = time.monotonic() - t0`; `server_left = ms_left / 1000`.
  - `local_before = item.seconds_left()` (để tính lệch).
  - `item.deadline = time.monotonic() - rtt / 2 + server_left`.
  - Nhãn `server_time` hiển thị **đúng con số server trả**: "Server: còn 28 s
    (lúc 14:03:05, ping 40 ms)". Nếu `|local_before - server_left| ≥ 0.5` thêm
    "· đồng hồ máy bạn lệch 1,2 s, đã chỉnh". Ghi một dòng vào log "Diễn biến".
  - Nếu `item_id` server ≠ món đang hiện, hoặc giá/người dẫn khác → coi là lệch trạng thái:
    cập nhật giá/người dẫn nếu cùng món; khác món thì `refresh_items()` và note "Trạng thái
    đã được đồng bộ lại". (Bình thường không xảy ra nhờ v1.1, nhưng phải xử lý.)
  - `E_ROOM_STATE`/`E_NOT_IN_ROOM`: note lỗi, xóa nhãn.
- Nhãn `server_time` bị xóa khi sang món mới.

### 6.4 Chat

- `QTextBrowser` chỉ đọc, `setOpenExternalLinks(False)`; mỗi tin một dòng HTML:
  `<span style="color:#5b6675">14:03</span> <b>binh</b>: nội dung`. **Bắt buộc**
  `html.escape()` cả username và nội dung; `\n` → `<br>`. Tin của mình tô màu khác, chủ
  phòng có nhãn "(chủ phòng)". Tự cuộn xuống cuối, trừ khi người dùng đang cuộn lên xem.
- Giờ hiển thị lấy từ `<sent_at>` (giờ server) đổi sang giờ máy: `time.localtime(int(ts))`.
- Ô nhập: `QLineEdit`, Enter để gửi; kiểm tra `len(text.encode()) ≤ 500` và không rỗng sau
  `strip()` trước khi gửi; hiển thị bộ đếm "123/500" khi > 400 byte. Gửi xong xóa ô.
  **Không tự thêm tin của mình vào khung** — chờ `EVT_CHAT` (server là nguồn sự thật).
- Lỗi: `E_RATE_LIMIT` → dòng hệ thống trong khung chat "Bạn gửi quá nhanh, chờ vài giây";
  thêm vào `ERROR_TEXT` của `models.py` cả `E_RATE_LIMIT` và `E_AUTO_MAX`.
- `enter()` (vào phòng lần đầu) và `on_rejoined()` khi `replay = 0` → **xóa khung chat** trước
  khi lịch sử `EVT_CHAT|0` tới (tín hiệu Qt giữ đúng thứ tự response → event). Với
  `replay = 1` giữ nguyên khung (tin lỡ sẽ được gửi bù).
- `EVT_CHAT` với `seq = 0` (lịch sử) hiển thị mờ hơn một chút; không ghi vào "Diễn biến".

### 6.5 Auto-bid

- Hàng: `QLineEdit` trần (placeholder "Trần tự động, ví dụ 900000"), `[Bật tự động]`,
  `[Hủy]`, nhãn trạng thái.
- Client giữ `self.auto_max: dict[int, int]` (item_id → trần). Chỉ một món active tại một
  thời điểm nên thực tế một phần tử.
- Kiểm tra trước khi gửi: có món, không phải chủ phòng, trần ≥ `min_bid()`,
  nếu có buynow thì trần < buynow (báo "Muốn trả từ giá mua ngay trở lên thì bấm Mua ngay").
  Server vẫn là bên quyết định.
- `OK_AUTO_BID` → lưu trần, nhãn "Đang bật: tự động trả tới tối đa 900.000 đ" (màu xanh),
  nút đổi thành "Cập nhật trần". `OK_AUTO_BID_CANCEL` → xóa.
- Trong `handle_event`:
  - `EVT_NEW_BID` của món có auto: nếu `leader != me` và `price + 10000 > auto_max` →
    xóa, nhãn đỏ "Auto-bid đã dừng: giá đã vượt trần của bạn", note vào log.
    Nếu `leader == me` và lượt này không do mình bấm tay (không có `_after_bid` đang chờ) →
    note "Auto-bid đã trả hộ bạn X".
  - `EVT_ITEM_SOLD/UNSOLD/ITEM_START` → xóa trạng thái auto của món cũ.
- Sau `on_rejoined` (và sau `enter` nếu có món), khi đã có `self.item`: gửi
  `AUTO_BID_STATUS|item_id` để khôi phục nhãn. (Gửi sau khi ảnh chụp/gửi bù đã tới: gọi trong
  `handle_event` lần đầu có `EVT_ITEM_START` sau khi vào lại, cờ `_need_auto_status`.)
- Chủ phòng: cả hàng bị tắt, tooltip "Chủ phòng không được trả giá".
- Bấm `Rời phòng` khi đang có auto-bid → hỏi xác nhận "Rời phòng sẽ hủy auto-bid. Tiếp tục?"
  (dùng `QMessageBox.question`, chỗ này chặn được vì không gấp).

### 6.6 Popup mạng trễ trong phòng

- `_tick()` (200 ms) gọi `win.monitor.on_tick(item.seconds_left() if item else None,
  can_bid, self.rtt)`. Giữ nhãn đỏ `net_warning` hiện có, popup là lớp thêm.
- `EVT_ITEM_START` → `win.monitor.on_new_item()`.

---

## 7. Tài liệu

- `PROTOCOL.md` v1.2 (mục 3 kế hoạch này), `DATA_MODEL.md` v1.2 (mục 4.1), cả hai có
  changelog và ngày.
- `README.md`: bảng "Ai sửa file nào" thêm `server/src/autobid.c` (Huy), `chat.c` bỏ chữ
  "chưa có", `client/auction_client/alerts.py` (Hòa); mục 5 thêm `--fake-delay-ms`; sửa link
  `docs/KE_HOACH_CP2.md` (file này không có trong repo: hoặc thêm file, hoặc bỏ link).
- `docs/HUONG_DAN_CODE.md`: thêm `chat.c`, `autobid.c`, `alerts.py` vào bản đồ code, mục
  "Tự kiểm tra" cho từng phần mới.
- `docs/DEMO_V1.2.md` (mới): kịch bản demo mục 9.

---

## 8. Kiểm thử

### 8.1–8.3 Mở rộng `tests/oap_test.py`

Thêm hàm `run_v12(P)` gọi trong `run()` **trước** phần "Tắt server và bật lại", dùng user
mới (`e1`, `e2`, `e3`, `e4`) để không dính trạng thái các phần trước. Cập nhật `Conn._track`
không cần đổi (đã xử lý `EVT_*` có số). Các kiểm tra, với `INC = 10000`:

**8.1 TIME_LEFT**
- Chưa vào phòng → `E_NOT_IN_ROOM`. Phòng `WAITING` → `E_ROOM_STATE`.
- Món 120 giây vừa lên sàn: `OK_TIME_LEFT|room|item|s|ms|price|-` với `s ∈ {119,120}`,
  `ms ∈ (118000, 120001]`, `price = start`.
- Sau một lượt BID: `price`, `leader` khớp.

**8.2 Chat**
- `CHAT|` (2 field, text rỗng) → `E_INVALID`. `CHAT|   ` → `E_INVALID`. 501 byte →
  `E_INVALID`. `CHAT` (thiếu field) → `E_SYNTAX`. Chưa vào phòng → `E_NOT_IN_ROOM`.
- `CHAT|xin chao\pmoi nguoi` → `OK_CHAT`; cả phòng (kể cả người gửi) nhận
  `EVT_CHAT|n|room|e1|<ts>|xin chao|moi nguoi`, số `n` liền mạch.
- Tin thứ 6 trong 10 giây → `E_RATE_LIMIT`.
- Người mới vào phòng (`last_seq = 0`): sau `OK_JOINED` nhận `EVT_CHAT|0|...` đúng số tin,
  đúng thứ tự, rồi `EVT_USER_JOINED`.
- Rớt mạng rồi vào lại với `last_seq` cũ: tin chat lỡ có trong phần gửi bù với số thật,
  **không** có bản `EVT_CHAT|0`.
- `server.log` không chứa nội dung chat (grep chuỗi `xin chao` trong log → không thấy),
  có `CHAT len=`.

**8.3 Auto-bid** (món: start 500000, buynow 3000000, 120 s; chủ e1; e2, e3, e4 tham gia)

| Bước | Lệnh | Mong đợi |
|---|---|---|
| a | e1 `AUTO_BID|i|600000` | `E_PERMISSION` |
| b | e2 `AUTO_BID|i|505000` | `E_BID_TOO_LOW` |
| c | e2 `AUTO_BID|i|3000000` | `E_AUTO_MAX` |
| d | e2 `AUTO_BID|i|600000` | `OK_AUTO_BID|i|600000`, rồi cả phòng `EVT_NEW_BID ... 510000 e2` |
| e | e3 `BID|i|550000` | `OK_BID`, `EVT_NEW_BID 550000 e3`, rồi `EVT_NEW_BID 560000 e2` |
| f | e3 `AUTO_BID|i|650000` | `OK_AUTO_BID`, **đúng một** `EVT_NEW_BID 610000 e3` |
| g | e2 `AUTO_BID_STATUS|i` | `OK_AUTO_BID_STATUS|i|0` (đã bị vượt trần, bị xóa) |
| h | e4 `AUTO_BID|i|640000` | `OK_AUTO_BID`, `EVT_NEW_BID 640000 e4` rồi `EVT_NEW_BID 650000 e3` |
| i | e3 `AUTO_BID_STATUS|i` | `…|650000` |
| j | e4 `AUTO_BID_CANCEL|i` | `E_NOT_FOUND` (đã tự xóa vì bị vượt) |
| k | e3 `AUTO_BID_CANCEL|i` | `OK_AUTO_BID_CANCEL|i` |
| l | e2 `BUY_NOW|i` | `OK_BUY_NOW`, `EVT_ITEM_SOLD ... BUYNOW` |
| m | `bids.txt` của thư mục tạm | có các dòng kind `AUTO` đúng số tiền trên |
| n | e3 `HISTORY` | có món i (auto-bid tính là tham gia) |

Thêm một ca gia hạn (phần `--slow`): món 60 s, auto-bid của e2 kích hoạt khi còn < 30 s →
`EVT_NEW_BID` của lượt trả hộ kèm `EVT_TIME_EXTENDED`.

Thêm ca rời phòng: e2 đặt auto-bid, `LEAVE_ROOM`, vào lại → `AUTO_BID_STATUS` = 0. Ca mất
kết nối: đóng socket của e2 (không LEAVE), người khác trả giá → e2 vẫn được trả hộ.

Chạy cả `--server server/build-asan/server` và `--slow`: phải PASS, ASan không báo gì.

### 8.5 Unit test client (`tests/test_client_logic.py`, chỉ dùng `unittest`)

- `NetworkMonitor` với đồng hồ giả: RTT 1.2 s → 1 lần `warn`; RTT dao động 1.1/0.9/1.2 trong
  30 s → **không** báo lại; RTT 2.5 s → `error`; `on_tick(5, True, 0.8)` → `late` một lần;
  gọi lại → không báo; `on_new_item()` rồi tick lại → báo; `can_bid=False` → không báo;
  2 `link_issue` trong 10 s → `loss`; `on_disconnected` → toast dính, `on_connected` → `ok`.
- `protocol.escape/unescape/build` với `|`, `\`, `\n`, chuỗi 4096 byte.
- Không import PySide6 trong file này (chạy được trong WSL không có GUI).

### 8.6 Checklist chạy tay (3–4 cửa sổ client)

1. Chat: gửi, nhận ở mọi cửa sổ, ký tự `| \ <b>` hiển thị đúng chữ (không thành HTML),
   tiếng Việt có dấu, spam 6 tin → thông báo chậm lại, người vào sau thấy 20 tin cũ.
2. Auto-bid: hai người bật trần khác nhau → chỉ 1–2 dòng giá mới, người trần cao thắng;
   người thua thấy "Auto-bid đã dừng"; chủ phòng không bật được; rời phòng hỏi xác nhận.
3. Làm mới thời gian: bấm → nhãn đúng số server, đồng hồ nhảy về đúng; F5 cũng chạy;
   bấm liên tục không dồn request.
4. Popup: chạy một client với `--fake-delay-ms 1500` → toast cam "mạng trễ"; với 2500 → đỏ;
   khi món còn < 10 s → toast đỏ "có thể tới sau khi hết giờ" một lần; tắt server → toast dính
   "Mất kết nối", bật lại → "Đã kết nối lại"; toast không chặn gõ số tiền và bấm Trả giá.
5. Rớt mạng thật (tắt Wi-Fi 15 s hoặc `--fake-delay-ms 4000`): vào lại, chat và giá được gửi
   bù đủ, auto-bid khôi phục nhãn.

---

## 9. Kịch bản demo (ghi vào `docs/DEMO_V1.2.md`)

1. Server trong WSL, 4 client: An (chủ), Bình, Chi, Dũng (Dũng chạy `--fake-delay-ms 1500`).
2. Chat chào nhau; Dũng vào muộn vẫn thấy lịch sử chat.
3. An thêm 2 món, bắt đầu. Bình bật auto-bid 900.000; Chi trả tay 600.000 → thấy auto-bid của
   Bình trả hộ ngay; Chi bật auto 850.000 → chỉ 2 dòng giá, Bình thắng 850.000 (Chi 840.000 rồi Bình 850.000).
4. Dũng thấy toast mạng trễ; khi còn < 10 s thấy toast đỏ; bấm "Làm mới thời gian" →
   nhãn "Server: còn N s, đồng hồ máy bạn lệch …, đã chỉnh".
5. Mở `data/server.log`: có `CHAT len=…`, `autobid by=…`, không có nội dung chat.

---

## 10. Những điểm dễ sai (đọc lại trước khi nộp PR)

- Quên `autobid_clear_item` ở `sell_now` → auto-bid "ma" của món cũ, `AUTO_BID_STATUS` sai.
- Phát `OK_*` sau event → sai luật P6 và client gán nhầm response.
- Ghi nội dung chat vào log qua `summary()` của `dispatch.c`.
- Chat history gửi cả khi `replay = 1` → client hiện tin trùng.
- Không `html.escape` chat → người khác chèn HTML vào giao diện.
- `QMessageBox.exec()` cho cảnh báo mạng → chặn người dùng đúng lúc cần trả giá.
- `time.sleep` của `--fake-delay-ms` đặt nhầm vào luồng GUI.
- Thêm field vào message v1.1 → hỏng client cũ và `oap_test.py`.
- `kx`/`ky` tính sai chẵn lẻ → lượt trả hộ chạm trần không hợp lệ. Bảng 8.3 là chuẩn.
