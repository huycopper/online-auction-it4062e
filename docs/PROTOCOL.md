# OAP — Online Auction Protocol v1.2.1

Application-layer protocol for the Online Auction project (Topic 3, IT4062E).
Built directly on raw TCP sockets. No third-party socket library is used.

> **Trạng thái: v1.2.1** ngày 20/12/2026: sửa lỗi đồng hồ, luật hòa trần auto-bid, giới hạn
> chống lạm dụng, lệnh `CLOSE_ROOM` cho chủ phòng (mục 15). Chỉ **thêm** lệnh `CLOSE_ROOM` và
> mã lỗi `E_LIMIT`; mọi message của v1.1 và v1.2 giữ nguyên format.
> **v1.2** ngày 19/12/2026. v1.2 chỉ **thêm** lệnh, event và mã lỗi, không đổi
> format message nào của v1.1: chat trong phòng, auto-bid, `TIME_LEFT` (nút làm mới thời gian)
> (mục 7, 10). Bản chốt trước là v1.1 (30/11/2026): cơ chế bảo đảm mọi thành viên nhận được
> event và gửi lại khi mất (mục 8, 11). Các thay đổi xem mục 15.
> Dữ liệu và lưu trữ phía server: xem `DATA_MODEL.md` v1.2.1. Mô hình hoạt động của các chức
> năng v1.2 và v1.2.1 (vì sao thiết kế như vậy): xem `THIET_KE_V1.2.md`.
> Bản v0.1 nằm trong commit đầu tiên của repo (`git log -- docs/PROTOCOL.md`). Các thay đổi so với v0.1 xem mục 15.
> Mã `P1`…`P17` là các điểm nhóm sửa khi chốt v1.0 từ bản nháp v0.1 (mục 15).

---

## 0. Quy tắc sửa tài liệu này

1. **Sửa tài liệu trước, sửa code sau.** Muốn đổi message nào thì sửa file này trước.
2. Tăng số phiên bản (v1.0 → v1.1) và ghi một dòng vào mục 15.
3. Báo cả nhóm. Thay đổi đụng tới phần của ai thì người đó phải biết trước khi merge.

---

## 1. Transport & framing

- Transport: **TCP**, một kết nối bền cho mỗi client.
- Server: C, Linux, một tiến trình, một luồng, dùng `select()`.
- Mã hóa: **UTF-8 text**.
- Một dòng = các field nối bằng `|`, kết thúc bằng `\n` (LF, 0x0A).
- Độ dài tối đa: **4096 byte** mỗi dòng, kể cả `\n` cuối. Áp dụng cho từng dòng
  của response nhiều dòng.
- Số là số nguyên hệ 10, không có dấu phân cách hàng nghìn.
- Giá trị "không có" ghi bằng `-` (ví dụ chưa có người dẫn giá). Username không
  thể là `-` vì chỉ gồm `[A-Za-z0-9_]`.

### Quy tắc framing (bắt buộc)

TCP là dòng byte, không có ranh giới message. Mỗi bên giữ một buffer nhận:

```
1. recv() vào cuối buffer, cộng dồn độ dài
2. Quét buffer tìm ký tự LF
3. Tìm thấy  -> cắt ra 1 dòng, xử lý, dịch phần còn lại về đầu buffer
4. Lặp lại bước 2 (một lần recv() có thể chứa 0, 1 hoặc nhiều dòng)
5. Không thấy -> giữ nguyên buffer, chờ recv() lần sau
6. Buffer đầy (4096 byte) mà vẫn chưa thấy LF
   -> gửi ERR|E_SYNTAX|Message too long rồi đóng kết nối (đóng sau khi gửi hết, mục 11)
```

`send()` cũng có thể gửi thiếu byte. Client (Python) dùng `sendall()`. Server
giữ phần còn lại trong send buffer của client đó và gửi tiếp khi `select()` báo
socket ghi được.

### Dữ liệu vào không chuẩn (P15)

- Dòng kết thúc bằng `\r\n`: bỏ `\r` ở cuối rồi xử lý bình thường.
- Dòng rỗng: bỏ qua, không trả lời.
- Escape không có trong bảng dưới (ví dụ `\x`): `ERR|E_SYNTAX`.

### Escaping

Trong một field, các ký tự sau phải được escape. Bên gửi escape từng field rồi
mới nối bằng `|`. Bên nhận tách theo `|` rồi mới bỏ escape từng field.

| Ký tự gốc | Escape |
|---|---|
| backslash | `\\` |
| pipe | `\p` |
| LF | `\n` |

---

## 2. Phân loại message

| Loại | Hướng | Ghi chú |
|---|---|---|
| **Request** | C → S | Mỗi request nhận đúng 1 response |
| **Response** | S → C | `OK_*` hoặc `ERR` |
| **Event** | S → C | Server chủ động đẩy, luôn bắt đầu bằng `EVT_` |
| **Xác nhận** (v1.1) | C → S | `ACK\|<room_id>\|<ev_seq>`. **Không có response.** Xem mục 8 |

**Quan trọng:** client phải luôn sẵn sàng nhận event bất cứ lúc nào, kể cả khi
đang chờ response. Vì vậy client bắt buộc có một luồng đọc riêng.

Từ v1.1, cả luồng đọc (gửi `ACK`) và luồng giao diện (gửi request) đều ghi vào
socket. Client dùng một khóa chung khi gửi để hai dòng không chen vào nhau.

### Thứ tự (P6)

1. Server xử lý request của mỗi kết nối **lần lượt theo thứ tự nhận**.
2. Client chỉ gửi request tiếp theo **sau khi đã nhận xong response** của
   request trước. Nhờ vậy response luôn khớp với request đang chờ. `ACK` không
   phải request: gửi được bất cứ lúc nào, kể cả khi đang chờ response.
3. Response luôn được gửi **trước** các event do chính request đó gây ra.
   Ví dụ: `OK_BID` trước `EVT_NEW_BID`, `OK_JOINED` trước `EVT_ITEM_START`.
4. Response nhiều dòng luôn liền một khối, **không có event chen giữa**:
   ```
   OK_<X>|<count>
   <count> dòng dữ liệu
   END_<X>
   ```
   Server ghi cả khối vào send buffer trong một lần.
5. Client phân loại dòng nhận được: bắt đầu bằng `EVT_` là event, còn lại thuộc
   response đang chờ.

### Response lỗi

```
ERR|<code>|<message>
```

`<message>` là câu tiếng Anh để đọc và ghi log. **Client xử lý theo `<code>`**,
không dựa vào `<message>`.

| Code | Ý nghĩa |
|---|---|
| `E_UNKNOWN_CMD` | Lệnh không có trong protocol |
| `E_SYNTAX` | Sai định dạng, sai số field, escape lạ, dòng quá dài |
| `E_INVALID` | Giá trị ngoài giới hạn ở mục 3 (độ dài, khoảng giá, thời lượng…) |
| `E_AUTH` | Chưa đăng nhập |
| `E_EXISTS` | Tên đăng nhập đã tồn tại |
| `E_CREDENTIAL` | Sai tài khoản hoặc mật khẩu |
| `E_ALREADY_LOGGED` | Kết nối này đã đăng nhập rồi |
| `E_NOT_FOUND` | Phòng / vật phẩm không tồn tại |
| `E_PERMISSION` | Không có quyền (không phải chủ phòng, hoặc chủ phòng tự trả giá) |
| `E_IN_ROOM` | Đang ở trong một phòng |
| `E_NOT_IN_ROOM` | Chưa vào phòng nào |
| `E_ROOM_STATE` | Sai trạng thái phòng (chưa bắt đầu / đã bắt đầu / đã kết thúc) |
| `E_NO_ITEM` | Phòng không có vật phẩm nào để đấu |
| `E_ITEM_CLOSED` | Vật phẩm không còn đang đấu (đã đóng hoặc chưa lên sàn) |
| `E_BID_TOO_LOW` | Giá trả thấp hơn giá hiện tại + 10000 |
| `E_SELF_BID` | Đang giữ giá cao nhất, không tự trả giá tiếp |
| `E_NO_BUYNOW` | Vật phẩm không có giá mua ngay, hoặc giá đấu đã đạt giá mua ngay |
| `E_RATE_LIMIT` | Gửi chat quá nhanh (v1.2). Từ v1.2.1 còn dùng cho: dồn request quá nhanh, tạo quá nhiều tài khoản từ một IP, tài khoản đang bị khóa đăng nhập, quá nhiều kết nối từ một IP (mục 11) |
| `E_LIMIT` | Đã có đủ `MAX_OPEN_ROOMS = 3` phòng chưa kết thúc (v1.2.1) |
| `E_AUTO_MAX` | Trần auto-bid không được ≥ giá mua ngay (v1.2) |
| `E_INTERNAL` | Lỗi server |

### Thứ tự kiểm tra lỗi

Server kiểm tra theo thứ tự sau và trả **lỗi đầu tiên** gặp phải:

```
E_UNKNOWN_CMD → E_SYNTAX → E_AUTH → E_INVALID → các lỗi riêng của từng lệnh
```

Lỗi riêng của từng lệnh được kiểm tra theo **đúng thứ tự liệt kê** ở mục của lệnh đó.

`ACK` không đi qua thứ tự này vì không bao giờ được trả lời. `ACK` sai thì server bỏ
qua và ghi `[WARN]` vào log (mục 8).

---

## 3. Giới hạn giá trị (P7)

Vượt giới hạn → `ERR|E_INVALID|<mô tả>`. Độ dài tính bằng **byte UTF-8** sau khi
bỏ escape.

| Giá trị | Giới hạn |
|---|---|
| username | 3–31 ký tự `[A-Za-z0-9_]`, phân biệt hoa thường |
| password | 1–64 byte |
| tên phòng, tên vật phẩm | 1–100 byte |
| mô tả vật phẩm | 0–1000 byte |
| từ khóa tìm kiếm | 1–100 byte |
| `start_price` | 1 … 1 000 000 000 000 (10¹²) VND |
| `buynow_price` | `0` (không cho mua ngay), hoặc từ `start_price + 10000` tới 10¹² |
| `amount` của BID | 1 … 10¹² |
| `duration_sec` | 60–3600 giây |
| `last_seq` của `JOIN_ROOM` (v1.1) | 0 … 2 147 483 647 |
| `text` của `CHAT` (v1.2) | 1–500 byte, không chỉ gồm khoảng trắng, không có ký tự điều khiển < 0x20 trừ `\n` |
| `max_amount` của `AUTO_BID` (v1.2) | 1 … 10¹² |

Giá dùng kiểu `long long` (64 bit) trong C. `int` chỉ chứa được tới khoảng 2,1 tỷ.

---

## 4. Xác thực

```
C → S : REGISTER|<username>|<password>
S → C : OK_REGISTER
      | ERR|E_EXISTS|Username already taken
      | ERR|E_INVALID|...
      | ERR|E_ALREADY_LOGGED|Log out first
      | ERR|E_RATE_LIMIT|Too many new accounts from this address, try later      (v1.2.1)

C → S : LOGIN|<username>|<password>
S → C : OK_LOGIN|<username>|<epoch>
      | ERR|E_RATE_LIMIT|Too many failed logins, wait <n> seconds               (v1.2.1)
      | ERR|E_CREDENTIAL|Invalid username or password
      | ERR|E_ALREADY_LOGGED|This connection is already logged in

C → S : LOGOUT
S → C : OK_LOGOUT
```

- `REGISTER` không tự đăng nhập. Client gửi `LOGIN` sau đó.
- **Chống tạo tài khoản hàng loạt (v1.2.1):** mỗi địa chỉ IP tạo tối đa `REGISTER_PER_IP = 20`
  tài khoản trong `REGISTER_WINDOW = 3600` giây. Kiểm tra sau `E_ALREADY_LOGGED`.
- **Chống đoán mật khẩu (v1.2.1):** sai mật khẩu `LOGIN_FAIL_LIMIT = 5` lần liên tiếp thì tài
  khoản bị khóa đăng nhập `LOGIN_LOCK_SECONDS = 30` giây: mọi `LOGIN` vào tài khoản đó (kể cả
  đúng mật khẩu) nhận `E_RATE_LIMIT`, kiểm tra trước cả mật khẩu. Đăng nhập đúng thì bộ đếm về 0.
  Một kết nối sai `CONN_FAIL_LIMIT = 10` lần (bất kể tài khoản nào) thì bị đóng sau khi gửi hết.
- Mọi request khác `REGISTER` / `LOGIN` / `PING` khi chưa đăng nhập → `ERR|E_AUTH`.
- **`<epoch>` (v1.1)** là Unix timestamp lúc server khởi động, đổi mỗi lần server
  khởi động lại. Số thứ tự event (`ev_seq`, mục 8) chỉ nằm trong RAM, nên client
  dùng `<epoch>` để biết số event cuối mình đã nhận còn dùng được không (mục 5).
- **Đăng nhập ở nơi khác (P10):** nếu tài khoản đang online trên một kết nối
  khác, lần `LOGIN` mới **thắng**. Server gửi `EVT_KICKED|logged in elsewhere`
  cho kết nối cũ, cho kết nối cũ rời phòng (như `LOGOUT`), đóng kết nối cũ sau khi
  đã gửi hết `EVT_KICKED` (mục 11), rồi trả `OK_LOGIN` cho kết nối mới. Cách này
  cũng giải phóng các phiên "ma" của client bị treo hoặc mất mạng.
- **`LOGOUT` khi đang ở trong phòng (P10):** server tự làm `LEAVE_ROOM` trước
  (gửi `EVT_USER_LEFT` cho phòng). Các lượt giá đã trả vẫn có hiệu lực. Kết nối
  TCP vẫn giữ, client có thể `LOGIN` lại.
- **Mật khẩu (P16):** server không lưu mật khẩu nguyên văn mà lưu dạng băm kèm
  salt, bằng `crypt()` kiểu SHA-512 (`DATA_MODEL.md` mục 7). Mật khẩu đi trên mạng ở
  dạng rõ, chấp nhận được trong phạm vi môn học và sẽ ghi rõ trong báo cáo.

---

## 5. Quản lý phòng

### Trạng thái phòng

```
WAITING   chưa bắt đầu: vào phòng được, chủ phòng thêm / xóa vật phẩm được
RUNNING   đang đấu giá: vào phòng được
FINISHED  đã hết hàng đợi: không vào được, xem kết quả bằng ROOM_RESULT
```

Phòng không bị xóa. Quyền chủ phòng gắn với **username**, không gắn với kết nối.

### Danh sách phòng

```
C → S : LIST_ROOMS
S → C : OK_ROOMS|<count>
        ROOM|<room_id>|<name>|<owner>|<status>|<member_count>|<item_count>
        ROOM|...
        END_ROOMS
```

Liệt kê mọi phòng, kể cả `FINISHED`, theo `room_id` tăng dần. `item_count` là
tổng số vật phẩm của phòng.

### Tạo / vào / rời phòng

```
C → S : CREATE_ROOM|<name>
S → C : OK_ROOM_CREATED|<room_id>
      | ERR|E_IN_ROOM|Leave your current room first
      | ERR|E_INVALID|...
      | ERR|E_LIMIT|You already have 3 open rooms                    (v1.2.1)

C → S : JOIN_ROOM|<room_id>|<last_seq>
S → C : OK_JOINED|<room_id>|<name>|<owner>|<status>|<member_count>|<ev_seq>|<replay>
      | ERR|E_NOT_FOUND|Room not found
      | ERR|E_IN_ROOM|Leave your current room first
      | ERR|E_ROOM_STATE|Room has finished

C → S : LEAVE_ROOM
S → C : OK_LEFT
      | ERR|E_NOT_IN_ROOM|You are not in a room
```

- **Mỗi client chỉ ở một phòng** tại một thời điểm. Đang ở phòng nào (kể cả
  chính phòng đó) mà gửi `JOIN_ROOM` → `E_IN_ROOM`.
- **Giới hạn phòng (v1.2.1):** mỗi người là chủ tối đa `MAX_OPEN_ROOMS = 3` phòng `WAITING`
  hoặc `RUNNING` cùng lúc, để một người không chiếm hết `MAX_ROOMS` phòng của server.
- **Sang phòng khác hủy auto-bid (v1.2.1):** `CREATE_ROOM` hoặc `JOIN_ROOM` vào phòng X thì mọi
  auto-bid của người đó ở phòng khác X bị xóa (mục 10.2). Vào lại chính phòng cũ thì giữ nguyên.
- **Người tạo phòng tự vào phòng (P9).** Sau `OK_ROOM_CREATED`, người tạo đã ở
  trong phòng, không cần gửi `JOIN_ROOM`. Phòng mới có `ev_seq = 0`, người tạo bắt
  đầu với `last_seq = 0`.

### Vào phòng và nhận bù event (v1.1)

`<last_seq>` là số event cuối của phòng này mà client đã nhận, trong **cùng một lần
chạy server** (cùng `<epoch>` của `OK_LOGIN`, mục 4). Vào phòng lần đầu, server đã
khởi động lại, hoặc client không chắc thì gửi `0`.

Server so `<last_seq>` với bộ đếm `ev_seq` hiện tại của phòng (mục 8):

| Điều kiện | `<replay>` | Sau `OK_JOINED`, server gửi riêng cho người vừa vào |
|---|---|---|
| `0 < last_seq ≤ ev_seq`, và event `last_seq + 1` còn trong ring buffer (hoặc `last_seq = ev_seq`, không thiếu gì) | `1` | Gửi bù các event `last_seq + 1` … `ev_seq`, đúng thứ tự, mỗi dòng giữ nguyên số của nó |
| Các trường hợp còn lại | `0` | Nếu phòng `RUNNING`: một `EVT_ITEM_START` với `ev_seq = 0` mang **trạng thái hiện tại** của món đang đấu (P2). Rồi (v1.2) tối đa 20 tin chat gần nhất của phòng dưới dạng `EVT_CHAT` với `ev_seq = 0`, cũ trước mới sau (mục 10) |

- `<ev_seq>` trong `OK_JOINED` là số event mới nhất của phòng **trước khi** có event
  vào phòng của chính người này. Khi `<replay> = 0`, client đặt `last_seq = <ev_seq>`.
- Khi `<replay> = 0` mà client đã từng ở phòng này (`<last_seq>` gửi lên lớn hơn 0),
  client gọi `ROOM_RESULT|<room_id>` (mục 9) để biết kết quả các món đã xong lúc
  mình vắng mặt.
- Sau phần gửi bù hoặc ảnh chụp, server tạo `EVT_USER_JOINED` cho **cả phòng, kể cả
  người vừa vào**. Thứ tự: `OK_JOINED` → event gửi bù hoặc ảnh chụp → `EVT_USER_JOINED`.

### Rời phòng

- Sau `OK_LEFT`, server gửi `EVT_USER_LEFT` cho các thành viên còn lại. Client bỏ
  `last_seq` của phòng vừa rời; server bỏ trạng thái chờ `ACK` của kết nối đó.
- **Chủ phòng rời phòng hoặc mất kết nối khi phòng còn `WAITING` (P9):** phòng
  vẫn còn. Chủ phòng vào lại được và vẫn quản lý được.
- **Phòng chuyển `FINISHED`:** thành viên vẫn ở trong phòng cho tới khi gửi
  `LEAVE_ROOM`.

### Chủ phòng kết thúc phòng (v1.2.1)

```
C → S : CLOSE_ROOM|<room_id>
S → C : OK_ROOM_CLOSED|<room_id>
      | ERR|E_INVALID|room_id must be a number
      | ERR|E_NOT_FOUND|Room not found
      | ERR|E_PERMISSION|Only the room owner can close the room
      | ERR|E_ROOM_STATE|Room has finished
        → (EVT_ITEM_SOLD | EVT_ITEM_UNSOLD của món đang đấu) → EVT_AUCTION_END cho cả phòng
```

- Chỉ chủ phòng, ở trạng thái `WAITING` hoặc `RUNNING`. Chủ phòng **không cần** đang ở trong
  phòng. Thứ tự kiểm tra như liệt kê.
- Phòng `RUNNING`: món đang đấu được chốt **ngay** như khi hết giờ: có người dẫn thì bán cho
  người dẫn với giá hiện tại (`EVT_ITEM_SOLD`, reason `AUCTION`), chưa ai trả thì
  `EVT_ITEM_UNSOLD`. Auto-bid của món đó bị xóa. Món kế tiếp **không** lên sàn.
- Mọi món `PENDING` còn lại của phòng chuyển `UNSOLD` (không có event riêng; xem
  `ROOM_RESULT` hoặc `LIST_ITEMS`).
- Phòng chuyển `FINISHED`, lưu file, rồi `EVT_AUCTION_END` (chốt trước, báo sau). Thứ tự:
  `OK_ROOM_CLOSED` → event của món → `EVT_AUCTION_END`.
- Đây là cách dừng một món bị hai người trả luân phiên kéo dài (mục 7), và cách giải phóng chỗ
  khi đã có đủ `MAX_OPEN_ROOMS` phòng chưa kết thúc.

---

## 6. Quản lý vật phẩm

Chỉ **chủ phòng** được thêm / xóa vật phẩm, và chỉ khi phòng ở `WAITING`.
Chủ phòng không cần đang ở trong phòng (lệnh đã mang `room_id`).

```
C → S : ADD_ITEM|<room_id>|<name>|<desc>|<start_price>|<buynow_price>|<duration_sec>
S → C : OK_ITEM_ADDED|<item_id>
      | ERR|E_NOT_FOUND|Room not found
      | ERR|E_PERMISSION|Only the room owner can add items
      | ERR|E_ROOM_STATE|Room has already started
      | ERR|E_INVALID|...

C → S : DEL_ITEM|<room_id>|<item_id>
S → C : OK_ITEM_DELETED
      | ERR|E_NOT_FOUND|Room or item not found
      | ERR|E_PERMISSION|Only the room owner can delete items
      | ERR|E_ROOM_STATE|Room has already started

C → S : LIST_ITEMS|<room_id>
S → C : OK_ITEMS|<count>
        ITEM|<item_id>|<name>|<desc>|<status>|<start_price>|<buynow_price>|<duration_sec>|<price>|<leader>
        ITEM|...
        END_ITEMS
      | ERR|E_NOT_FOUND|Room not found
```

- `item_id` là số duy nhất trong toàn hệ thống.
- **Thứ tự hàng đợi** = thứ tự thêm vào (`item_id` tăng dần).
- `LIST_ITEMS` dùng được với phòng ở mọi trạng thái, không cần vào phòng. Đề bài
  yêu cầu xem được món đã đấu, đang đấu và sắp đấu.
- `buynow_price = 0` nghĩa là không cho mua ngay.

`status` của vật phẩm và ý nghĩa của `<price>`, `<leader>` (P13):

| `status` | Nghĩa | `<price>` | `<leader>` |
|---|---|---|---|
| `PENDING` | đang chờ trong hàng đợi | `start_price` | `-` |
| `ACTIVE` | đang đấu | giá hiện tại | người đang dẫn, `-` nếu chưa ai trả |
| `SOLD` | đã bán | giá bán | người thắng |
| `UNSOLD` | hết giờ, không ai trả giá | `start_price` | `-` |

---

## 7. Luồng đấu giá

```
C → S : START_AUCTION|<room_id>
S → C : OK_STARTED
      | ERR|E_NOT_FOUND|Room not found
      | ERR|E_PERMISSION|Only the room owner can start
      | ERR|E_ROOM_STATE|Room already started
      | ERR|E_NO_ITEM|Room has no items
        → phòng chuyển RUNNING, broadcast EVT_ITEM_START của món đầu tiên

C → S : BID|<item_id>|<amount>
S → C : OK_BID|<item_id>|<new_price>
      | OK_BUY_NOW|<item_id>|<buynow_price>     (khi amount ≥ buynow_price, xem dưới)
      | ERR|E_NOT_IN_ROOM|You are not in a room
      | ERR|E_ROOM_STATE|Auction is not running
      | ERR|E_ITEM_CLOSED|Item is no longer on the floor
      | ERR|E_PERMISSION|Room owner cannot bid
      | ERR|E_SELF_BID|You are already the highest bidder
      | ERR|E_BID_TOO_LOW|Minimum bid is <min>
        → broadcast EVT_NEW_BID (và EVT_TIME_EXTENDED nếu được gia hạn)

C → S : BUY_NOW|<item_id>
S → C : OK_BUY_NOW|<item_id>|<price>
      | ERR|E_NOT_IN_ROOM|You are not in a room
      | ERR|E_ROOM_STATE|Auction is not running
      | ERR|E_ITEM_CLOSED|Item is no longer on the floor
      | ERR|E_PERMISSION|Room owner cannot buy
      | ERR|E_NO_BUYNOW|Buy-now is not available for this item
        → broadcast EVT_ITEM_SOLD (reason = BUYNOW), rồi món kế tiếp
```

`BID` và `BUY_NOW` áp dụng cho phòng mà client đang ở. `item_id` phải đúng là
món đang `ACTIVE` của phòng đó, nếu không → `E_ITEM_CLOSED` (P1). Client lấy
`item_id` từ `EVT_ITEM_START`.

### Luật trả giá

```
MIN_INCREMENT = 10000 VND
amount hợp lệ  <=>  amount >= current_price + MIN_INCREMENT
```

- Chưa ai trả giá thì `current_price = start_price`, nên lượt đầu tiên phải
  ≥ `start_price + 10000`.
- **Chủ phòng không được trả giá hay mua ngay** trong phòng của mình (P11).
- Người đang giữ giá cao nhất không được trả tiếp (`E_SELF_BID`), nhưng **được**
  mua ngay.

### Luật mua ngay (P3)

- `BUY_NOW` chỉ hợp lệ khi `buynow_price > 0` **và** `current_price < buynow_price`.
  Ngược lại → `E_NO_BUYNOW`.
- Một lượt `BID` hợp lệ có `amount ≥ buynow_price` (với `buynow_price > 0`) được
  xử lý **như `BUY_NOW`**: món bán ngay với giá `buynow_price`, server trả
  `OK_BUY_NOW|<item_id>|<buynow_price>` thay cho `OK_BID`.

### Luật thời gian (chống sniping)

```
WARNING_THRESHOLD = 30 giây
EXTENSION         = 30 giây

Khi món lên sàn:
    deadline = now + duration_sec, warned = 0

Mỗi vòng lặp, khi warned = 0 và (deadline - now) <= 30:
    → EVT_TIME_WARNING, warned = 1

Khi có BID hợp lệ và (deadline - now) <= 30:
    → deadline = now + 30
    → warned = 1                (P5: không gửi lại EVT_TIME_WARNING)
    → EVT_NEW_BID rồi EVT_TIME_EXTENDED
```

- **BID hợp lệ nếu nó tới server trước `deadline + BID_GRACE_MS` (P12, v1.2.1).**
  `BID_GRACE_MS = 1000`. Mỗi dòng lệnh được đóng **mốc tới** (arrival stamp): giờ
  `CLOCK_MONOTONIC` lúc `select()` báo có dữ liệu, không phải lúc server xử lý tới dòng đó.
  Nếu `select()` trả về ngay (≤ 2 ms, tức là dữ liệu đã nằm chờ sẵn) thì lấy mốc lúc bắt đầu
  gọi `select()`. Server đọc hết các socket trước rồi mới chạy hẹn giờ đóng món, nên một lượt
  trả giá đã tới trong cùng vòng lặp không bị đóng món "chen trước". Khi xử lý `BID` hoặc
  `BUY_NOW`, server kiểm tra `mốc tới >= deadline + BID_GRACE_MS` trước tiên. Nếu đã quá,
  server đóng món (gửi event như mục "Khi hết giờ"), rồi trả `E_ITEM_CLOSED` cho lượt đó.
  Hẹn giờ cũng chỉ đóng món khi `now >= deadline + BID_GRACE_MS`.
  - 1 giây ân hạn bù cho cả hai nguồn trễ: server bận xử lý hàng đợi, và mạng chậm (một lượt
    bấm lúc đồng hồ client còn 1 giây, tới server sau 0 tới 1 giây vẫn được tính).
  - Client không cần biết ân hạn: đồng hồ vẫn về 0 đúng `deadline`, rồi hiện "Đang chốt…".
    Lượt trả giá hợp lệ trong ân hạn gia hạn món như bình thường (`deadline = now + 30000`).
  - Không tin giờ do client gửi lên: client có thể sửa giờ máy. Mốc tới là của server.
- `seconds_left` trong event = số giây còn lại, **làm tròn xuống** (v1.2.1; trước đó làm tròn
  lên), tính theo đồng hồ server (P4). Client tự tính deadline = giờ máy client + `seconds_left`.
  Làm tròn lên khiến đồng hồ client chạy dư tới gần 1 giây: người dùng còn thấy "1 giây" và bấm
  trả giá khi server đã đóng món. Làm tròn xuống thì đồng hồ client không bao giờ dư; muốn chính
  xác tới mili giây thì dùng `TIME_LEFT`.
- **Đồng hồ đơn điệu (v1.2.1):** mọi hẹn giờ của server (deadline, cảnh báo 30 giây, gửi lại
  event, im lặng 30 giây, đóng kết nối, chống spam) tính bằng mili giây theo `CLOCK_MONOTONIC`.
  Đồng hồ này không nhảy khi NTP chỉnh giờ hay WSL thức dậy sau khi máy ngủ. Giờ thật
  (`time(NULL)`) chỉ dùng cho mốc ghi file, log và field hiển thị (`<sent_at>`, `<ended_at>`).
- **Gia hạn không giới hạn số lần.** Mỗi lần gia hạn đặt `deadline = now + 30000 ms` (v1.2.1: đủ
  30 giây, không mất phần lẻ của giây). Hai người trả luân phiên có thể giữ món mở rất lâu (mỗi
  lượt tốn ít nhất 10000); chủ phòng là người quyết định dừng, bằng `CLOSE_ROOM` (mục 5, v1.2.1).

### Làm mới thời gian (v1.2)

Event có thể tới chậm, nên client có nút "Làm mới": hỏi thẳng server số giây còn lại.

```
C → S : TIME_LEFT
S → C : OK_TIME_LEFT|<room_id>|<item_id>|<seconds_left>|<ms_left>|<current_price>|<leader>
      | ERR|E_NOT_IN_ROOM|You are not in a room
      | ERR|E_ROOM_STATE|Auction is not running
```

- Áp dụng cho phòng client đang ở. Phòng không `RUNNING`, hoặc không có món `ACTIVE`
  → `E_ROOM_STATE`.
- `<seconds_left>` như trong event. `<ms_left>` là số mili giây còn lại (≥ 0), để client chỉnh
  đồng hồ chính xác. `<leader>` là `-` nếu chưa ai trả giá.
- Client v1.2.1 tự gửi `TIME_LEFT` khi món lên sàn, khi nhận `EVT_TIME_WARNING` và sau mỗi
  `EVT_TIME_EXTENDED`, để đồng hồ khớp server tới mili giây đúng lúc từng giây quan trọng.
- **Không** chốt món trong lệnh này dù đã quá giờ: trả `0`, vòng `select()` kế tiếp sẽ chốt
  và gửi event như thường. Không sinh event, không ghi file.
- Client hiển thị đúng con số server trả về và đặt lại đồng hồ đếm ngược theo nó.

### Khi hết giờ

```
Có người trả giá  → EVT_ITEM_SOLD (reason = AUCTION)
Không ai trả giá  → EVT_ITEM_UNSOLD

Còn vật phẩm PENDING → EVT_ITEM_START cho món kế tiếp, ngay lập tức
Hết hàng đợi         → EVT_AUCTION_END, phòng chuyển FINISHED
```

Mọi thay đổi ở trên đều theo luật **chốt trước, báo sau** (mục 8): server cập nhật
RAM và ghi file xong rồi mới gửi event.

---

## 8. Danh sách event (S → C)

```
EVT_ITEM_START|<ev_seq>|<room_id>|<item_id>|<name>|<desc>|<start_price>|<buynow_price>|<current_price>|<leader>|<seconds_left>
EVT_NEW_BID|<ev_seq>|<room_id>|<item_id>|<price>|<bidder>|<seconds_left>
EVT_TIME_WARNING|<ev_seq>|<room_id>|<item_id>|<seconds_left>
EVT_TIME_EXTENDED|<ev_seq>|<room_id>|<item_id>|<seconds_left>
EVT_ITEM_SOLD|<ev_seq>|<room_id>|<item_id>|<price>|<winner>|<reason>
EVT_ITEM_UNSOLD|<ev_seq>|<room_id>|<item_id>
EVT_AUCTION_END|<ev_seq>|<room_id>
EVT_USER_JOINED|<ev_seq>|<room_id>|<username>|<member_count>
EVT_USER_LEFT|<ev_seq>|<room_id>|<username>|<member_count>
EVT_CHAT|<ev_seq>|<room_id>|<username>|<sent_at>|<text>      (v1.2, mục 10)
EVT_KICKED|<reason>
```

| Event | Gửi cho |
|---|---|
| `EVT_ITEM_START` | Cả phòng khi món lên sàn. Ảnh chụp có `ev_seq = 0` gửi riêng người vừa vào (mục 5) |
| `EVT_NEW_BID`, `EVT_TIME_WARNING`, `EVT_TIME_EXTENDED` | Cả phòng, kể cả người vừa trả giá |
| `EVT_ITEM_SOLD`, `EVT_ITEM_UNSOLD`, `EVT_AUCTION_END` | Cả phòng |
| `EVT_USER_JOINED` | Cả phòng, **kể cả người vừa vào** (đổi ở v1.1) |
| `EVT_USER_LEFT` | Các thành viên còn lại. Người rời đã ra khỏi phòng nên không nhận |
| `EVT_CHAT` | Cả phòng, kể cả người gửi. Lịch sử chat gửi riêng người vừa vào mang `ev_seq = 0` (mục 10) |
| `EVT_KICKED` | Một kết nối, không đánh số. Server đóng kết nối sau khi gửi hết (mục 11) |

- Khi món mới lên sàn: `current_price = start_price`, `leader = -`,
  `seconds_left = duration_sec`.
- `<reason>` của `EVT_ITEM_SOLD`: `AUCTION` | `BUYNOW`.
- `<reason>` của `EVT_KICKED`: `logged in elsewhere` | `server shutdown`.

### Đánh số, xác nhận và gửi lại (v1.1)

Mục tiêu: **mọi thành viên của phòng đều nhận được mọi event của phòng**, và server
**phát hiện được ai chưa nhận để gửi lại**.

TCP chưa đủ cho việc này. `send()` thành công chỉ có nghĩa là dữ liệu đã vào buffer
phía server. Khi kết nối chết, server không biết dòng nào đã tới client, dòng nào
chưa. Chỉ chính client mới xác nhận được.

**Số thứ tự**

- *Event của phòng* là mọi event ở bảng trên trừ `EVT_KICKED`. Chúng mang `<ev_seq>`
  ở field thứ nhất.
- Mỗi phòng có một bộ đếm `ev_seq`, bằng 0 khi server khởi động và chỉ nằm trong RAM.
  Mỗi event của phòng lấy số `ev_seq + 1`. Số chỉ tăng, không dùng lại.
- Event của phòng gửi cho **mọi thành viên của phòng tại lúc event được tạo**, kể cả
  người gây ra nó. Nhờ vậy dãy số mỗi thành viên nhận được luôn liền mạch.
- Server giữ ít nhất `EVENT_RING` event gần nhất của mỗi phòng để gửi lại. Từ v1.2
  `EVENT_RING = 256` (chat làm phòng sinh nhiều event hơn); từ v1.2.1 `EVENT_RING = 1024`, vì
  20 người chat ở mức tối đa đã sinh 10 event mỗi giây.
- `ev_seq = 0` chỉ dùng cho ảnh chụp trạng thái khi vào phòng (mục 5): không thuộc
  dãy số, không `ACK`.

**Client xác nhận**

```
C → S : ACK|<room_id>|<ev_seq>          (không có response)
```

- `ACK` cộng dồn: "đã nhận và xử lý xong mọi event của phòng tới số này".
- Client gửi `ACK` sau khi xử lý event. Nhận nhiều event liền nhau thì có thể chỉ
  `ACK` số lớn nhất.
- Client nhớ `last_seq` của phòng đang ở. Khi nhận event có số `n`:

| Trường hợp | Client làm |
|---|---|
| `n = 0` | Ảnh chụp: áp dụng, không đổi `last_seq`, không `ACK` |
| `n = last_seq + 1` | Áp dụng, `last_seq = n`, rồi `ACK` |
| `n ≤ last_seq` | Bản trùng do server gửi lại: bỏ qua, gửi lại `ACK\|<room_id>\|<last_seq>` |
| `n > last_seq + 1` | Hụt số: không áp dụng, gửi `ACK\|<room_id>\|<last_seq>`. Server sẽ gửi lại từ `last_seq + 1` |

- `ACK` sai (chưa đăng nhập, không ở phòng đó, số lớn hơn `ev_seq` của phòng, sai cú
  pháp): server bỏ qua và ghi `[WARN]` vào log, không trả lời gì.

**Server phát hiện và gửi lại**

Với mỗi client đang ở trong phòng, server nhớ `acked_seq`, `retries` và `retry_at`.

```
ACK_TIMEOUT = 3 giây
MAX_RETRIES = 3

Khi gửi event mới cho client mà trước đó client đã ACK đủ:
    retry_at = now + ACK_TIMEOUT, retries = 0

Khi nhận ACK|room|n hợp lệ, với acked_seq < n <= ev_seq của phòng:
    acked_seq = n, retries = 0
    acked_seq = ev_seq  → không chờ gì nữa
    ngược lại           → retry_at = now + ACK_TIMEOUT

Khi now >= retry_at:
    retries = MAX_RETRIES                  → đóng kết nối (như mất kết nối, mục 11)
    event acked_seq + 1 đã ra khỏi ring    → đóng kết nối; vào lại sẽ nhận ảnh chụp
    ngược lại → gửi lại các event acked_seq + 1 … min(ev_seq, acked_seq + RESEND_BATCH)
                retries = retries + 1, retry_at = now + ACK_TIMEOUT

v1.2.1: RESEND_BATCH = 32. Gửi lại theo lô thay vì dội cả phần tồn lên đường truyền đang yếu.
Khi nhận ACK tiến lên trong lúc đang gửi lại (retries > 0) mà vẫn còn thiếu, lô kế tiếp được
gửi ngay (retry_at = now) thay vì chờ thêm ACK_TIMEOUT.
```

- Client không trả lời gì thì bị đóng kết nối sau khoảng **12 giây**: gửi lại 3 lần,
  mỗi lần chờ 3 giây.
- Khi gửi lại hoặc gửi bù, **`<seconds_left>` được tính lại** theo đồng hồ lúc gửi:
  món còn `ACTIVE` thì là số giây còn lại thật, món đã đóng thì là `0`. Các field
  khác giữ nguyên như lần gửi đầu.
- Timeout của `select()` là mốc gần nhất trong ba loại: deadline của các món đang
  đấu, `retry_at` của các client, và mốc im lặng 30 giây (mục 11).

**Chốt trước, báo sau**

Khi dữ liệu thay đổi (lượt giá hợp lệ, món bán, món không bán được, phòng kết thúc),
server cập nhật RAM và ghi file (`DATA_MODEL.md` mục 5) **xong rồi mới** tạo event và
đưa vào send buffer. Server có sập giữa lúc đang gửi cho cả phòng thì khi khởi động
lại vẫn đọc đúng kết quả đã báo cho một phần phòng.

---

## 9. Tìm kiếm & lịch sử

```
C → S : SEARCH_ITEMS|<keyword>
S → C : OK_SEARCH|<count>
        FOUND|<room_id>|<room_name>|<room_status>|<item_id>|<item_name>|<status>|<price>
        FOUND|...
        END_SEARCH

C → S : HISTORY
S → C : OK_HISTORY|<count>
        HIST|<room_id>|<room_name>|<item_id>|<item_name>|<final_price>|<won>|<ended_at>
        HIST|...
        END_HISTORY

C → S : ROOM_RESULT|<room_id>
S → C : OK_ROOM_RESULT|<count>
        RESULT|<item_id>|<item_name>|<status>|<final_price>|<winner>|<reason>
        RESULT|...
        END_ROOM_RESULT
      | ERR|E_NOT_FOUND|Room not found
```

- **SEARCH_ITEMS:** tìm chuỗi con trong tên và mô tả vật phẩm, không phân biệt
  hoa thường với chữ cái ASCII. Trả tối đa 50 kết quả, theo `item_id` tăng dần.
  `<price>` có nghĩa như bảng ở mục 6.
- **HISTORY:** các món đã kết thúc mà người dùng **đã tham gia**, tức là đã có ít
  nhất một lượt BID hợp lệ hoặc đã mua ngay. `<won>` = `1` nếu người dùng thắng
  món đó, `0` nếu chỉ tham gia. `<ended_at>` là Unix timestamp theo giờ server,
  chỉ dùng để hiển thị. Mới nhất ở trên.
- **ROOM_RESULT:** các món **đã kết thúc** của phòng (`SOLD` hoặc `UNSOLD`), dùng
  được khi phòng `RUNNING` hoặc `FINISHED`. Với `UNSOLD`: `final_price = 0`,
  `winner = -`, `reason = -`.
- Tìm theo khung giờ (time slot) chưa chốt, xem mục 14.

---

## 10. Nâng cao: chat và auto-bid (v1.2)

### 10.1 Chat trong phòng

```
C → S : CHAT|<text>
S → C : OK_CHAT
      | ERR|E_INVALID|Chat text must be 1-500 bytes
      | ERR|E_NOT_IN_ROOM|You are not in a room
      | ERR|E_RATE_LIMIT|Too many messages, slow down
        → broadcast EVT_CHAT cho cả phòng, kể cả người gửi

EVT_CHAT|<ev_seq>|<room_id>|<username>|<sent_at>|<text>
```

- `EVT_CHAT` là **event của phòng** (mục 8): có `<ev_seq>`, vào ring buffer, được `ACK`,
  gửi lại và gửi bù như mọi event. Không có `<seconds_left>`. `<sent_at>` là Unix timestamp
  theo giờ server, `<text>` là field cuối.
- Chat được ở mọi trạng thái phòng khi còn ở trong phòng. Chủ phòng chat được.
- Thứ tự kiểm tra: `E_INVALID` (độ dài, chỉ khoảng trắng, ký tự điều khiển) →
  `E_NOT_IN_ROOM` → `E_RATE_LIMIT`. Thứ tự message: `OK_CHAT` rồi `EVT_CHAT` (P6).
- **Chống spam:** mỗi kết nối tối đa `CHAT_BURST = 5` tin trong `CHAT_WINDOW = 10` giây.
  Tin bị từ chối thì không được gửi và không tính vào hạn mức.
- **Lịch sử:** server giữ `CHAT_HISTORY = 20` tin gần nhất của mỗi phòng trong RAM. Khi
  `JOIN_ROOM` cho `<replay> = 0`, sau ảnh chụp `EVT_ITEM_START|0|...` (nếu có) server gửi riêng
  người vừa vào các tin đó dưới dạng `EVT_CHAT|0|...`, cũ trước mới sau. `ev_seq = 0`:
  không thuộc dãy số, không `ACK`. Khi `<replay> = 1` không gửi, vì tin lỡ đã nằm trong phần
  gửi bù. Thứ tự: `OK_JOINED` → (gửi bù) hoặc (ảnh chụp món + lịch sử chat) → `EVT_USER_JOINED`.
- Chat không lưu xuống file, và **server không ghi nội dung chat vào log**, chỉ ghi
  `CHAT len=<n>`.

### 10.2 Auto-bid

```
C → S : AUTO_BID|<item_id>|<max_amount>
S → C : OK_AUTO_BID|<item_id>|<max_amount>
      | ERR|E_NOT_IN_ROOM|You are not in a room
      | ERR|E_ROOM_STATE|Auction is not running
      | ERR|E_ITEM_CLOSED|Item is no longer on the floor
      | ERR|E_PERMISSION|Room owner cannot bid
      | ERR|E_BID_TOO_LOW|Auto-bid limit must be at least <price + 10000>
      | ERR|E_AUTO_MAX|Auto-bid limit must be below the buy-now price <buynow>
        → nếu người đặt không đang dẫn, server trả giá hộ ngay (EVT_NEW_BID ...)

C → S : AUTO_BID_CANCEL|<item_id>
S → C : OK_AUTO_BID_CANCEL|<item_id>
      | ERR|E_NOT_FOUND|No auto-bid for this item

C → S : AUTO_BID_STATUS|<item_id>
S → C : OK_AUTO_BID_STATUS|<item_id>|<max_amount>       (0 = không có auto-bid)
```

Thứ tự kiểm tra của `AUTO_BID`: `E_INVALID` → `E_NOT_IN_ROOM` → `E_ROOM_STATE` →
`E_ITEM_CLOSED` (kể cả P12) → `E_PERMISSION` → `E_BID_TOO_LOW` (`max < price + 10000`) →
`E_AUTO_MAX` (`buynow_price > 0` và `max ≥ buynow_price`).
`AUTO_BID_CANCEL` và `AUTO_BID_STATUS` chỉ cần đăng nhập, không cần đang ở trong phòng.

**Luật:**

1. Auto-bid gắn với **(username, item_id)**, chỉ đặt được cho món đang `ACTIVE` của phòng
   mình đang ở. Đặt lại thì thay trần cũ. Người đang dẫn giá đặt được (chỉ ghi nhận).
2. **Auto-bid không bao giờ mua ngay**: trần luôn < `buynow_price`.
3. Ý nghĩa: "khi tôi không dẫn giá, server trả hộ `giá hiện tại + 10000`, lần lượt, tới khi
   chạm trần". Mọi lượt trả hộ là lượt `BID` hợp lệ: ≥ giá hiện tại + 10000, ghi `bids.txt`
   (kind `AUTO`), tính gia hạn 30 giây, broadcast `EVT_NEW_BID` như thường.
4. **Nén chuỗi trả giá qua lại.** Khi hai auto-bid đấu nhau, server không phát từng bước
   10000 mà tính thẳng kết quả của chuỗi "+10000 luân phiên" rồi chỉ phát **1 hoặc 2**
   `EVT_NEW_BID`. Kết quả (giá cuối, người dẫn, người bị loại) giống hệt chạy từng bước.
   Gọi `P` là giá hiện tại, `L` người đang dẫn (trần `x` nếu có auto-bid, ngược lại `x = P`),
   `Y` người thách đấu có trần `y` cao nhất (hòa giữa các người thách đấu: đặt sớm hơn được
   chọn). Với `INC = 10000`,
   `kx` = số chẵn lớn nhất ≤ `(x - P) / INC`, `ky` = số lẻ lớn nhất ≤ `(y - P) / INC`:
   - `ky > kx`: `Y` thắng, một lượt giá `P + (kx + 1) * INC` của `Y`.
   - ngược lại: hai lượt, `Y` trả `P + ky * INC` rồi `L` trả `P + (ky + 1) * INC`, `L` thắng.
   **Luật hòa trần (v1.2.1):** nếu `L` có auto-bid và `y ≤ x` thì `L` **luôn thắng**. `Y` trả tới
   bước lẻ `j = min(ky, kx - 1)` (bước lớn nhất mà `L` còn đáp được), rồi `L` trả bước `j + 1`;
   `j < 1` thì không ai trả gì, `L` giữ giá. Auto-bid của `Y` không bị xóa (chưa bị vượt trần),
   nó chạy tiếp nếu `L` hủy hoặc bị người khác vượt. Trước v1.2.1 công thức chạy từng bước làm
   `Y` thắng khi `(y - P) / INC` là số lẻ, trái với câu "người đang dẫn thắng" của v1.2.
   Ví dụ: `P = 110000`, `L` trần 160000, `Y` đặt trần 160000 → `Y` 140000, `L` 150000, `L` dẫn.
5. Kích hoạt ngay sau mỗi lượt giá hợp lệ (tay hoặc tự động) và ngay sau `OK_AUTO_BID`.
6. Auto-bid **vẫn chạy khi người đặt mất kết nối** (như lượt giá đã trả, mục 11). Bị xóa
   khi: `AUTO_BID_CANCEL`; người đặt gửi `LEAVE_ROOM` (mất kết nối hay `LOGOUT` thì **không**
   xóa); người đặt `CREATE_ROOM` hoặc `JOIN_ROOM` sang phòng khác (v1.2.1: trước đó auto-bid vẫn
   trả hộ ở phòng cũ trong khi người đặt đang ở phòng khác và không thấy gì); món đóng (bán, mua
   ngay, không bán được); bị vượt trần.
7. **Không có event riêng báo "auto-bid đã hết"** (đóng `EVT_OUTBID` theo phương án B ở mục 14).
   Client tự suy ra từ `EVT_NEW_BID`: món của mình, người dẫn không phải mình,
   `price + 10000 > trần` của mình. Sau khi kết nối lại, client hỏi `AUTO_BID_STATUS`.
8. Auto-bid chỉ nằm trong RAM. Server khởi động lại thì phòng đang chạy đã `FINISHED` (mục 11).
9. Thứ tự message: `OK_BID` (hoặc `OK_AUTO_BID`) → `EVT_NEW_BID` của lượt tay
   (→ `EVT_TIME_EXTENDED`) → các `EVT_NEW_BID` trả hộ (mỗi cái có thể kèm `EVT_TIME_EXTENDED`).

### 10.3 Cảnh báo mạng trễ (chỉ phía client)

Không có message mới. Client đo RTT bằng `PING` (5 giây một lần khi đang ở phòng) và bằng
mọi response. Thanh trạng thái có **huy hiệu ping** (v1.2.1): xanh khi RTT < 300 ms, vàng khi
< 1 giây, đỏ khi ≥ 1 giây. Client hiện thông báo nổi không chặn thao tác khi RTT ≥ 1 giây,
khi một request chờ quá 3 giây, khi nhận event bị gửi lại (dấu hiệu mất gói), và khi mất hoặc
có lại kết nối. v1.2.1 bỏ cảnh báo "sắp hết giờ mà mạng chậm" vì server đã có 1 giây ân hạn
(mục 7).

Khi `BID` bị `E_BID_TOO_LOW` (có người trả trước), client điền ngay giá tối thiểu trong lỗi
vào ô số tiền, rồi tự gửi `TIME_LEFT` để cập nhật giá, người dẫn và đồng hồ mà không cần bấm
Làm mới. Sau `E_ITEM_CLOSED` client cũng tự gửi `TIME_LEFT`.

---

## 11. Mất kết nối & khởi động lại

- **Client mất kết nối khi đang trong phòng:** xóa khỏi danh sách thành viên,
  broadcast `EVT_USER_LEFT`. **Các lượt trả giá đã đặt vẫn có hiệu lực**, người
  mất kết nối vẫn có thể thắng và thấy kết quả trong `HISTORY`.
- **Chủ phòng mất kết nối khi phòng đang `RUNNING`:** phiên **vẫn tiếp tục**,
  server tự chạy hết hàng đợi.
- **Server đóng:** gửi `EVT_KICKED|server shutdown` cho tất cả rồi đóng kết nối theo
  luật "đóng sau khi gửi hết" ở dưới.
- **Server khởi động lại (P17):** phòng nào đang `RUNNING` chuyển thành
  `FINISHED`, và mọi món `ACTIVE` hoặc `PENDING` của phòng đó chuyển thành
  `UNSOLD`. Server ghi việc này vào log. Chi tiết ở `DATA_MODEL.md` mục 6. Mọi bộ đếm
  `ev_seq` bắt đầu lại từ 0 và `<epoch>` đổi, nên client phải vào lại phòng với
  `last_seq = 0`.

- **Một thư mục dữ liệu chỉ một server (v1.2.1):** server giữ khóa `flock()` trên
  `<data_dir>/server.lock` suốt lúc chạy. Server thứ hai trỏ vào cùng thư mục thì in lỗi và thoát
  với mã 1, không đụng vào dữ liệu. Khóa tự nhả khi tiến trình chết, kể cả khi crash. Trước đó
  hai server cùng thư mục ghi đè `users.txt`, `rooms.txt` của nhau. Hai server trên hai thư mục
  khác nhau là hai nhà đấu giá riêng: phòng số 1 bên này không phải phòng số 1 bên kia, client
  nối lại vào server khác (cùng host:port) nhận `<epoch>` khác nên vào lại bằng ảnh chụp.

### Chống lạm dụng (v1.2.1)

- **Dồn request:** mỗi kết nối có một xô `REQ_BURST = 200` token, hồi `REQ_PER_SEC = 40` token
  mỗi giây. Mỗi request tốn 1 token (`ACK` và `PING` không tốn). Hết token thì request bị bỏ và
  nhận `ERR|E_RATE_LIMIT|Too many requests, slow down`; nợ quá 200 token thì bị đóng kết nối.
- **Số kết nối:** tối đa `MAX_CONN_PER_IP = 32` kết nối cùng lúc từ một IP. Kết nối thứ 33 nhận
  `ERR|E_RATE_LIMIT|Too many connections from this address` rồi bị đóng ngay.
- Tài khoản và phòng: mục 4 và mục 5.

### Heartbeat (v1.1)

```
C → S : PING
S → C : OK_PONG

PING_INTERVAL = 10 giây
IDLE_TIMEOUT  = 30 giây
```

- `PING` là request bình thường (theo luật P6), dùng được cả khi chưa đăng nhập.
- Client gửi `PING` khi đã 10 giây chưa gửi gì lên server (v1.2: 5 giây khi đang ở trong
  phòng, để số đo RTT luôn mới cho cảnh báo mạng trễ, mục 10.3). Không nhận được `OK_PONG`
  trong 10 giây thì client coi kết nối đã chết, đóng nó và kết nối lại.
- Server không nhận được byte nào từ một kết nối trong 30 giây thì đóng kết nối đó.

### Server phát hiện client đã chết (v1.1)

Server coi một client là mất kết nối khi gặp một trong bốn dấu hiệu:

1. `recv()` trả `0` (client đóng) hoặc báo lỗi.
2. `send()` báo lỗi, ví dụ `EPIPE` hoặc `ECONNRESET`.
3. Gửi lại `MAX_RETRIES` lần mà vẫn không có `ACK` (mục 8).
4. Im lặng quá `IDLE_TIMEOUT`.

Cả bốn đều xử lý như "Client mất kết nối" ở trên: rời phòng, `EVT_USER_LEFT` cho phần
còn lại của phòng, gỡ phiên, đóng socket. Ring buffer của phòng vẫn giữ nguyên để client
quay lại còn được gửi bù.

### Client quay lại sau khi mất kết nối (v1.1)

1. `connect()` lại và `LOGIN`.
2. `<epoch>` trong `OK_LOGIN` trùng với lần trước thì gửi `JOIN_ROOM|<room_id>|<last_seq>`.
   Khác (server đã khởi động lại) thì gửi `JOIN_ROOM|<room_id>|0`.
3. Nhận event gửi bù hoặc ảnh chụp theo mục 5. Nếu `<replay> = 0`, gọi `ROOM_RESULT`.

Nếu đang chờ response của `BID` hoặc `BUY_NOW` thì kết nối đứt, client **không** gửi lại
ngay. Client đọc trạng thái sau khi vào lại phòng để biết lượt đó đã được nhận chưa.
Gửi lại cũng an toàn: lượt trước đã được nhận thì server trả `E_SELF_BID`,
`E_BID_TOO_LOW` hoặc `E_ITEM_CLOSED`, không bao giờ tính hai lần.

Người không quay lại phiên đó nữa vẫn thấy kết quả ở lần đăng nhập sau qua `HISTORY`
và `ROOM_RESULT`, vì kết quả đã được ghi file trước khi báo (mục 8).

### Đóng kết nối sau khi gửi hết (v1.1)

Khi server chủ động đóng một kết nối có kèm thông báo (`EVT_KICKED`, dòng quá dài), server
đánh dấu kết nối đó là "đang đóng", không đọc thêm dữ liệu từ nó, và chỉ `close()` khi
send buffer đã gửi hết hoặc sau `CLOSE_FLUSH_TIMEOUT = 2` giây.

---

## 12. Ví dụ

### 12.1 Một phiên hoàn chỉnh

Góc nhìn của client Bình. An là chủ phòng, Chi và Dũng là người tham gia khác. Trước
khi Bình vào, phòng đã có một event (Chi vào phòng, số 1).

```
C → S   LOGIN|binh|1234
S → C   OK_LOGIN|binh|1795996800
C → S   LIST_ROOMS
S → C   OK_ROOMS|1
S → C   ROOM|1|Do co Ha Noi|an|WAITING|2|2
S → C   END_ROOMS
C → S   JOIN_ROOM|1|0                        (lần đầu vào phòng này)
S → C   OK_JOINED|1|Do co Ha Noi|an|WAITING|3|1|0
S → C   EVT_USER_JOINED|2|1|binh|3           (Bình cũng nhận event của chính mình)
C → S   ACK|1|2

        ... An gửi START_AUCTION|1 ...

S → C   EVT_ITEM_START|3|1|1|Binh gom|Gom Bat Trang|500000|3000000|500000|-|120
C → S   ACK|1|3
C → S   BID|1|505000
S → C   ERR|E_BID_TOO_LOW|Minimum bid is 510000
C → S   BID|1|510000
S → C   OK_BID|1|510000
S → C   EVT_NEW_BID|4|1|1|510000|binh|95
C → S   ACK|1|4

        ... Chi trả 550000 ...

S → C   EVT_NEW_BID|5|1|1|550000|chi|62
C → S   ACK|1|5
S → C   EVT_TIME_WARNING|6|1|1|30
C → S   ACK|1|6
C → S   BID|1|850000                         (lúc còn 12 giây)
S → C   OK_BID|1|850000
S → C   EVT_NEW_BID|7|1|1|850000|binh|30
S → C   EVT_TIME_EXTENDED|8|1|1|30
C → S   ACK|1|8                              (ACK cộng dồn cho cả 7 và 8)

        ... không ai trả thêm; Bình đã 10 giây chưa gửi gì ...

C → S   PING
S → C   OK_PONG

        ... hết 30 giây ...

S → C   EVT_ITEM_SOLD|9|1|1|850000|binh|AUCTION
S → C   EVT_ITEM_START|10|1|2|Dong ho cu|Dong ho co|200000|1000000|200000|-|120
C → S   ACK|1|10

        ... Dũng vào phòng rồi gửi BUY_NOW|2 ...

S → C   EVT_USER_JOINED|11|1|dung|4
S → C   EVT_ITEM_SOLD|12|1|2|1000000|dung|BUYNOW
S → C   EVT_AUCTION_END|13|1
C → S   ACK|1|13
```

### 12.2 Mất mạng và được gửi bù (v1.1)

Góc nhìn của client Chi, ở một phiên khác của phòng 1. Bình vừa trả 850000 lúc còn
12 giây. Sơ đồ của ví dụ này có trong trang "Luồng giao thức OAP" của nhóm, mục 5.

```
S → C   EVT_NEW_BID|41|1|1|850000|binh|30
C → S   ACK|1|41

        ... Wi-Fi của Chi rớt. Server gửi EVT_TIME_EXTENDED|42|1|1|30, gói không tới ...
        ... Không có ACK 42: server gửi lại ở giây 3, 6, 9, vẫn không có ACK ...
        ... Giây 12: server đóng kết nối của Chi, An và Bình nhận EVT_USER_LEFT|43|1|chi|2 ...
        ... Món 1 bán cho Bình (số 44), món 2 lên sàn (số 45). Chi không nhận được gì ...
        ... Chi có mạng lại, connect() mới ...

C → S   LOGIN|chi|5678
S → C   OK_LOGIN|chi|1795996800              (epoch như cũ: server chưa khởi động lại)
C → S   JOIN_ROOM|1|41
S → C   OK_JOINED|1|Do co Ha Noi|an|RUNNING|3|45|1
S → C   EVT_TIME_EXTENDED|42|1|1|0           (gửi bù; món 1 đã đóng nên seconds_left = 0)
S → C   EVT_USER_LEFT|43|1|chi|2
S → C   EVT_ITEM_SOLD|44|1|1|850000|binh|AUCTION
S → C   EVT_ITEM_START|45|1|2|Dong ho cu|Dong ho co|200000|1000000|200000|-|97
S → C   EVT_USER_JOINED|46|1|chi|3
C → S   ACK|1|46                             (cả phòng đã nhận đủ tới 46)
```

Dòng số 45 có `seconds_left = 97` vì server tính lại theo đồng hồ lúc gửi bù.

---

## 13. Đối chiếu thang điểm

| Chức năng | Điểm | Message liên quan |
|---|---|---|
| Stream handling | 1 | mục 1 |
| Socket I/O trên server | 2 | vòng lặp `select()` |
| Đăng ký, quản lý tài khoản | 2 | `REGISTER` |
| Đăng nhập, quản lý phiên | 2 | `LOGIN` `LOGOUT` `EVT_KICKED` |
| Kiểm soát truy cập phòng | 1 | `E_PERMISSION` `E_IN_ROOM` `E_NOT_IN_ROOM` |
| Tạo phòng | 1 | `CREATE_ROOM` |
| Liệt kê phòng | 1 | `LIST_ROOMS` |
| Tạo vật phẩm | 2 | `ADD_ITEM` |
| Xóa vật phẩm | 1 | `DEL_ITEM` |
| Vào phòng | 2 | `JOIN_ROOM` |
| Trả giá | 2 | `BID` + `EVT_NEW_BID` |
| Mua ngay | 1 | `BUY_NOW` |
| Ghi log | 1 | `server.log` |
| Cảnh báo 30s + gia hạn | 2 | `EVT_TIME_WARNING` `EVT_TIME_EXTENDED` |
| Nâng cao | 2-10 | mục 9 (tìm kiếm, lịch sử), 10 (chat, auto-bid, `TIME_LEFT`, cảnh báo mạng trễ); bảo đảm nhận event (`ACK`, gửi lại, gửi bù) ở mục 8, 11; hạn chót công bằng mục 7; `CLOSE_ROOM` mục 5; chống lạm dụng mục 4, 5, 11 |
| GUI | 3 | client |

---

## 14. Còn mở

| Mục | Nội dung | Khi nào chốt |
|---|---|---|
| P14 | Đề bài yêu cầu "search by time slot". Phương án A: thêm giờ bắt đầu dự kiến cho phòng (`CREATE_ROOM|name|start_at`) và tìm theo khoảng giờ. Phương án B: tìm theo khoảng thời gian món đã được đấu (`ended_at`). Hiện `SEARCH_ITEMS` mới tìm theo từ khóa | Việc tiếp theo |
| — | Thống kê trong `HISTORY` (số phiên tham gia, số món thắng, tổng tiền) | Việc tiếp theo |
| P16 | Đã chọn `crypt()` có sẵn của hệ thống (`DATA_MODEL.md` mục 7). Không phải thư viện socket nên không vi phạm Lec00 | Đã dùng từ v1.0 |
| — | ~~Luật chi tiết của chat và auto-bid~~ | Đã chốt ở v1.2 (mục 10) |
| — | ~~`EVT_OUTBID`~~ | Đã chốt ở v1.2: chọn phương án B, bỏ event này, client tự suy ra từ `EVT_NEW_BID` (mục 10.2, luật 7) |
| — | Các hằng số `ACK_TIMEOUT` 3 s, `MAX_RETRIES` 3, `PING_INTERVAL` 10 s, `IDLE_TIMEOUT` 30 s, `EVENT_RING` 1024, `CLOSE_FLUSH_TIMEOUT` 2 s đã chạy ổn trong test; có thể chỉnh khi chạy nhiều người hơn | Khi cần |
| — | ~~Yêu cầu "mọi người phải nhận được, phát hiện được ai chưa nhận và gửi lại" của Checkpoint 2~~ | Đã làm ở v1.1 (mục 8, 11) |

---

## 15. Lịch sử thay đổi

### v1.2.1 — 20/12/2026

Sửa lỗi sau khi rà soát v1.2 (đồng hồ, độ trễ, lạm dụng). Không đổi format message nào của v1.1.

- Mục 2: thêm `E_LIMIT`; `E_RATE_LIMIT` dùng thêm cho các giới hạn mới.
- Mục 4: giới hạn tạo tài khoản theo IP, khóa đăng nhập khi sai mật khẩu nhiều lần.
- Mục 5: tối đa 3 phòng chưa kết thúc mỗi người; sang phòng khác thì hủy auto-bid ở phòng cũ.
- Mục 5: thêm `CLOSE_ROOM` / `OK_ROOM_CLOSED`: chủ phòng kết thúc phòng bất cứ lúc nào.
- Mục 7: `seconds_left` làm tròn xuống; hẹn giờ theo đồng hồ đơn điệu; gia hạn đủ 30000 ms,
  không giới hạn số lần (chủ phòng dừng bằng `CLOSE_ROOM`).
- Mục 7: lượt trả giá xét theo mốc tới server, ân hạn `BID_GRACE_MS` = 1000 ms sau deadline;
  server đọc socket trước, chạy hẹn giờ sau.
- Mục 10.3: huy hiệu ping xanh/vàng/đỏ; bỏ cảnh báo "trả giá có thể trễ"; sau `E_BID_TOO_LOW`
  client hiện giá mới và đồng hồ ngay.
- Mục 8: `EVENT_RING` 1024; gửi lại theo lô 32 event.
- Mục 10.2: luật hòa trần (người đang dẫn luôn thắng khi `y ≤ x`), hủy auto-bid khi sang phòng khác.
- Mục 11: khóa thư mục dữ liệu, giới hạn dồn request và số kết nối mỗi IP.

### v1.2 — 19/12/2026

Hoàn thành ba việc "Planned next" của Checkpoint 2 và thêm cảnh báo mạng trễ. Chỉ thêm,
không đổi format message của v1.1.

- Mục 2: thêm mã lỗi `E_RATE_LIMIT`, `E_AUTO_MAX`.
- Mục 3: thêm giới hạn `text` của `CHAT` và `max_amount` của `AUTO_BID`.
- Mục 5: lịch sử chat gửi cho người vào phòng khi `<replay> = 0`.
- Mục 7: thêm `TIME_LEFT` / `OK_TIME_LEFT` (nút làm mới thời gian).
- Mục 8: thêm `EVT_CHAT`; `EVENT_RING` tăng từ 64 lên 256.
- Mục 10: chat (10.1), auto-bid với luật nén chuỗi trả giá (10.2), cảnh báo mạng trễ phía
  client (10.3). `bids.txt` có thêm kind `AUTO`.
- Mục 14: đóng hai dòng chat/auto-bid và `EVT_OUTBID` (phương án B).

### v1.1 — 30/11/2026

Theo yêu cầu của thầy: mọi người trong phòng phải nhận được event, và phải có cơ chế
phát hiện ai chưa nhận để gửi lại.

- Mục 2: thêm loại message thứ tư, `ACK`, không có response và không phải chờ lượt.
  Client dùng một khóa chung khi gửi.
- Mục 3: thêm giới hạn của `last_seq`.
- Mục 4: `OK_LOGIN` thêm `<epoch>`. `PING` dùng được khi chưa đăng nhập. Kết nối cũ
  bị đá chỉ đóng sau khi đã gửi hết `EVT_KICKED`.
- Mục 5: `JOIN_ROOM` thêm `<last_seq>`. `OK_JOINED` thêm `<ev_seq>` và `<replay>`. Vào
  lại phòng thì được gửi bù, hoặc nhận ảnh chụp có `ev_seq = 0`. `EVT_USER_JOINED` gửi
  cả cho người vừa vào.
- Mục 7: thay đổi dữ liệu theo luật chốt trước, báo sau.
- Mục 8: mọi event của phòng thêm `<ev_seq>` ở field đầu. Thêm luật đánh số theo phòng,
  `ACK` cộng dồn, gửi lại sau 3 giây tối đa 3 lần, ring buffer 64 event, tính lại
  `seconds_left` khi gửi lại, chốt trước báo sau.
- Mục 10: chat và auto-bid dời sang v1.2.
- Mục 11: thêm `PING` / `OK_PONG`, đóng kết nối im lặng 30 giây, bốn dấu hiệu client
  đã chết, cách client quay lại phòng, đóng kết nối sau khi gửi hết.
- Mục 12: ví dụ 12.1 có số thứ tự và `ACK`. Thêm ví dụ 12.2 mất mạng rồi được gửi bù.
- **Kéo theo `DATA_MODEL.md` (chưa sửa):** `room_t` thêm `ev_seq` và ring buffer 64
  event; `client_t` thêm `acked_seq`, `retries`, `retry_at`, `last_rx`, `closing`,
  `close_at`; thêm biến toàn cục `server_epoch`.

### v1.0.1 — 18/10/2026

- Mục 11: khi server khởi động lại, món `PENDING` của phòng đang đấu dở cũng
  chuyển `UNSOLD`, khớp với `DATA_MODEL.md` mục 6.
- Mục 4 và mục 14: ghi rõ cách băm mật khẩu là `crypt()` kiểu SHA-512.

### v1.0 — 18/10/2026

- **P1** `BID|<item_id>|<amount>` và `BUY_NOW|<item_id>`. Thêm `E_ITEM_CLOSED`.
  `OK_BID` và `OK_BUY_NOW` trả kèm `item_id`.
- **P2** `EVT_ITEM_START` mang trạng thái hiện tại (`current_price`, `leader`),
  dùng cả khi vào phòng đang chạy.
- **P3** Chỉ mua ngay được khi giá hiện tại < giá mua ngay. BID ≥ giá mua ngay
  được xử lý như mua ngay. `buynow_price` = 0 hoặc ≥ `start_price + 10000`. Thêm
  `E_NO_BUYNOW`, bỏ dùng `E_NOT_FOUND` cho mua ngay.
- **P4** Mọi event dùng `seconds_left` thay cho `deadline` (Unix timestamp).
- **P5** Gia hạn giữ `warned = 1`, không gửi lại `EVT_TIME_WARNING`.
- **P6** Thêm luật thứ tự: request lần lượt, response trước event, response
  nhiều dòng liền khối.
- **P7** Thêm bảng giới hạn giá trị (mục 3) và mã lỗi `E_INVALID`.
- **P8** Thêm `E_UNKNOWN_CMD`. Mỗi lệnh liệt kê đủ lỗi. Thêm thứ tự kiểm tra lỗi.
- **P9** Người tạo phòng tự vào phòng. Không vào được phòng `FINISHED`. Phòng
  không bị xóa khi chủ phòng rời đi. `OK_JOINED` thêm `owner`.
- **P10** Đăng nhập mới đá phiên cũ (`EVT_KICKED|logged in elsewhere`). `LOGOUT`
  kéo theo `LEAVE_ROOM`.
- **P11** Chủ phòng không được trả giá hay mua ngay trong phòng mình.
- **P12** BID chỉ hợp lệ nếu server đọc được trước deadline.
- **P13** Dòng tìm kiếm đổi từ `RESULT` thành `FOUND`. Dòng `ITEM` thêm `desc`,
  `duration_sec` và quy định nghĩa của `price`, `leader` theo trạng thái.
  `ROOM_RESULT` thêm `status`.
- **P15** Bỏ `\r` cuối dòng, bỏ qua dòng rỗng, báo lỗi trước khi đóng kết nối vì
  dòng quá dài.
- **P16** Mật khẩu lưu dạng băm kèm salt.
- **P17** Luật khi server khởi động lại giữa phiên đấu.

### v0.1

Bản nháp đầu tiên, xem commit đầu tiên của repo.
