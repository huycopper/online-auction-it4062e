# Thiết kế các chức năng v1.2 và v1.2.1

Tài liệu này giải thích **mô hình hoạt động** của các chức năng nhóm làm sau Checkpoint 2:
vấn đề cần giải, cách hệ thống giải, và vì sao chọn cách đó. Đặc tả message chính thức nằm
ở `PROTOCOL.md` (mục 5, 7, 10, 11); struct và hằng số nằm ở `DATA_MODEL.md`.

| Phiên bản | Ngày | Nội dung |
|---|---|---|
| v1.2 | 19/12/2026 | Ba việc đã hứa ở Checkpoint 2 (chat, auto-bid, nút làm mới thời gian) và cảnh báo mạng trễ |
| v1.2.1 | 20/12/2026 | Kết quả rà soát thời gian và lạm dụng của nhóm: đồng hồ đơn điệu, 1 giây ân hạn, luật hòa trần auto-bid, `CLOSE_ROOM`, giới hạn chống lạm dụng, khóa thư mục dữ liệu |

Nguyên tắc chung của cả hai bản: **chỉ thêm lệnh, event và mã lỗi, không đổi format message
nào của v1.1.** Client và bộ test cũ vẫn chạy nguyên.

---

## 1. Chat trong phòng

**Mô hình: chat là một event của phòng.** `CHAT|text` sinh ra `EVT_CHAT`, đi qua đúng con
đường của `EVT_NEW_BID`: có `ev_seq`, nằm trong ring buffer, được `ACK`, gửi lại và gửi bù.
Nhờ vậy chat có sẵn bảo đảm "không mất tin" của v1.1 mà không phải viết thêm cơ chế nào.

| Câu hỏi | Cách làm | Lý do |
|---|---|---|
| Người vào sau thấy gì? | Server giữ 20 tin gần nhất mỗi phòng trong RAM, gửi riêng cho người vừa vào dưới dạng `EVT_CHAT|0|…` | `ev_seq = 0` là ảnh chụp, không thuộc dãy số nên không cần `ACK`. Vào lại có gửi bù (`replay = 1`) thì không gửi, tránh tin trùng |
| Chống spam? | Mỗi kết nối nhớ thời điểm 5 tin gần nhất trong một mảng vòng. Tin mới cách tin thứ 5 trước đó dưới 10 giây thì `E_RATE_LIMIT` | Cửa sổ trượt chính xác, chỉ tốn 5 ô nhớ mỗi kết nối |
| Có lưu không? | Không ghi file, log chỉ ghi `CHAT len=<n>` | Nội dung chat là dữ liệu riêng của người dùng, không phải hoạt động cần kiểm tra |
| Hiển thị an toàn? | Client `html.escape()` cả tên và nội dung, không tự thêm tin của mình mà chờ `EVT_CHAT` | Không ai chèn được HTML vào giao diện người khác; server là nguồn sự thật nên mọi cửa sổ thấy cùng thứ tự |

## 2. Làm mới thời gian và đồng bộ đồng hồ client

**Vấn đề.** Event tới chậm thì đồng hồ đếm ngược ở client chạy dư. Người dùng thấy còn 1
giây nhưng server đã hết giờ.

**Mô hình.** Server là đồng hồ duy nhất có giá trị. Client hỏi `TIME_LEFT` và nhận
`<ms_left>`, rồi đặt:

```
deadline_client = time.monotonic() - RTT / 2 + ms_left / 1000
```

- Trừ nửa RTT vì câu trả lời mất khoảng nửa vòng mới tới client.
- Dùng `time.monotonic()` để người dùng chỉnh giờ máy cũng không ảnh hưởng.
- Client tự gửi `TIME_LEFT` ở ba lúc quan trọng: món lên sàn, nhận cảnh báo 30 giây, sau mỗi
  lần gia hạn. Nút "Làm mới thời gian" (F5) để người dùng tự hỏi thêm; nút bị tắt trong lúc
  chờ nên bấm liên tục không dồn request.
- `seconds_left` trong mọi event được **làm tròn xuống** (v1.2.1). Làm tròn lên khiến đồng hồ
  client dư tới gần 1 giây; làm tròn xuống thì không bao giờ dư.
- `TIME_LEFT` không bao giờ chốt món, kể cả khi đã quá giờ: trả `0`, việc chốt để cho vòng
  hẹn giờ, nên chỉ có một chỗ trong code đóng món.

## 3. Auto-bid (trả giá tự động)

**Mô hình: trả hộ có trần** (proxy bidding). Người dùng đặt trần `max`. Mỗi khi họ không
dẫn giá, server trả hộ `giá hiện tại + 10.000`, cho tới khi chạm trần. Mọi lượt trả hộ là
một lượt `BID` thật: kiểm tra mức tăng tối thiểu, ghi `bids.txt` với kind `AUTO`, tính gia
hạn 30 giây, gửi `EVT_NEW_BID` cho cả phòng.

**Vấn đề khi hai auto-bid đấu nhau.** Trần 600.000 và 900.000 bắt đầu từ 500.000 sẽ sinh ra
hàng chục lượt "+10.000" luân phiên trong cùng một lệnh, mỗi lượt một event cho cả phòng.

**Thuật toán nén chuỗi.** Server tính thẳng kết quả của chuỗi luân phiên, chỉ phát 1 hoặc 2
`EVT_NEW_BID`. Gọi `P` là giá hiện tại, `INC = 10.000`, `L` là người đang dẫn (trần `x` nếu
có auto-bid, không thì `x = P`), `Y` là người thách đấu có trần `y` cao nhất (bằng nhau thì
người đặt trước được chọn).

```
Chuỗi từng bước:  Y trả P+1·INC, L trả P+2·INC, Y trả P+3·INC, ...
Y trả được các bước lẻ ≤ ky   (ky = số lẻ lớn nhất ≤ (y − P) / INC)
L trả được các bước chẵn ≤ kx (kx = số chẵn lớn nhất ≤ (x − P) / INC)

Nếu L có auto-bid và y ≤ x (luật hòa trần, L luôn thắng):
    j = min(ky, kx − 1)      bước lẻ lớn nhất mà L còn đáp được
    j ≥ 1:  hai lượt  Y = P + j·INC,  rồi  L = P + (j + 1)·INC
    j < 1:  không ai trả, L giữ giá
Ngược lại:
    ky > kx:  L hết trần trước, Y thắng bằng một lượt  Y = P + (kx + 1)·INC
    ky ≤ kx:  Y hết trần trước, hai lượt  Y = P + ky·INC,  rồi  L = P + (ky + 1)·INC
```

Vòng lặp chạy lại sau mỗi lượt (có thể còn người thách đấu thứ ba). Giá tăng ngặt sau mỗi
vòng nên vòng lặp chắc chắn dừng.

**Ví dụ.** `P = 500.000`. Bình đặt trần 900.000 nên dẫn ở 510.000. Chi trả tay 600.000,
Bình được trả hộ 610.000. Chi bật auto-bid trần 850.000: `P = 610.000`, `x = 900.000`,
`y = 850.000`, `ky = 23`, `kx = 28`, `j = 23` → chỉ hai event: Chi 840.000, Bình 850.000.
Chạy từng bước cũng ra đúng kết quả đó, nhưng tốn 24 event.

**Luật hòa trần (v1.2.1): người đang dẫn thắng.** Bản v1.2 dùng công thức theo chẵn lẻ nên
khi hai trần bằng nhau, người thách đấu thắng nếu `(y − P) / INC` lẻ. Ví dụ `P = 110.000`, hai
trần 160.000: bản cũ cho người thách đấu thắng, bản mới cho Y 140.000, L 150.000, L dẫn. Luật
mới khớp với cách đấu giá thật: ai đặt mức đó trước thì giữ.

**Vòng đời của một auto-bid.**

| Sự kiện | Auto-bid |
|---|---|
| Người đặt mất kết nối hoặc `LOGOUT` | **Vẫn chạy**, giống lượt giá đã trả vẫn có hiệu lực |
| `AUTO_BID_CANCEL`, `LEAVE_ROOM` | Bị xóa (ý định rời rõ ràng) |
| Người đặt tạo hoặc vào phòng khác (v1.2.1) | Bị xóa, để không trả hộ ở nơi người đặt không còn nhìn thấy |
| Món đóng (bán, mua ngay, không bán được) | Bị xóa |
| Bị vượt trần | Bị xóa. Không có event riêng: client tự suy ra từ `EVT_NEW_BID` |

Auto-bid không bao giờ mua ngay (trần phải nhỏ hơn giá mua ngay, `E_AUTO_MAX`), chủ phòng
không đặt được, và chỉ nằm trong RAM.

## 4. Hạn chót công bằng (v1.2.1)

**Vấn đề.** Hai người trả giá trong giây cuối, mạng mỗi người trễ khác nhau. Ai được tính?

**Mô hình: đồng hồ server quyết định, theo mốc tới.**

1. **Đồng hồ đơn điệu.** Mọi hẹn giờ của server (deadline, cảnh báo, gửi lại event, đóng
   kết nối im lặng, chống spam) tính bằng mili giây theo `CLOCK_MONOTONIC` (`clock.c`). NTP
   chỉnh giờ hay máy thức dậy sau khi ngủ không làm deadline nhảy. Giờ thật chỉ dùng để ghi
   file và log.
2. **Mốc tới.** Mỗi dòng lệnh được đóng mốc lúc `select()` báo có dữ liệu, không phải lúc
   server xử lý tới. Server bận xử lý 50 lệnh trước đó cũng không làm lượt trả giá bị trễ.
3. **Đọc trước, hẹn giờ sau.** Mỗi vòng lặp server đọc hết các socket rồi mới chạy hẹn giờ
   đóng món, nên lượt trả giá đã tới không bị đóng món "chen trước".
4. **1 giây ân hạn** (`BID_GRACE_MS = 1000`). Lượt trả giá tới trước `deadline + 1000 ms` vẫn
   được tính và gia hạn món như thường. Một người bấm khi đồng hồ còn 1 giây, gói tin tới
   server chậm tới 1 giây, vẫn được tính. Client không cần biết ân hạn: đồng hồ về 0 đúng
   deadline rồi hiện "Đang chốt…".

```
 … 30 s ──── cảnh báo ──── deadline ──── deadline + 1 s ────▶
             bid ở đây đặt lại          ân hạn   món đóng, lượt tới sau
             đồng hồ về 30 s                     nhận E_ITEM_CLOSED
```

Nhóm **không** hứa "ai bấm trước thắng": server không biết lúc người dùng bấm, và TCP không
sắp thứ tự byte giữa các client khác nhau. Thứ tự tới server là thứ tự được tính.

## 5. Chủ phòng kết thúc phòng (v1.2.1)

Gia hạn 30 giây không giới hạn số lần, nên hai người trả luân phiên có thể giữ món mở rất
lâu. Thay vì đặt trần số lần gia hạn (làm người trả giá thật bị thiệt), nhóm giao quyết định
cho chủ phòng: `CLOSE_ROOM` ở bất kỳ lúc nào. Món đang đấu bán cho người dẫn với giá hiện tại
(hoặc không bán được nếu chưa ai trả), các món còn chờ thành `UNSOLD`, phòng `FINISHED`.

## 6. Hiện độ trễ mạng (phía client)

Không có message mới. Mô hình tách hai lớp để phần quyết định test được mà không cần Qt:

- `NetworkMonitor` (`netmonitor.py`, thuần Python) nhận số đo và quyết định khi nào báo.
- `ToastHost` (`toasts.py`, Qt) chỉ vẽ thông báo nổi ở góc cửa sổ, không modal, nên không
  chặn việc gõ số tiền và bấm Trả giá.

**Đo RTT.** Luồng mạng đo thời gian của mọi response. Khi người dùng ngồi xem mà không gửi
gì, `PING` 5 giây một lần trong phòng (10 giây ở sảnh) để số đo luôn mới.

| Hiển thị | Điều kiện | Chống lặp |
|---|---|---|
| Huy hiệu ping | Xanh < 300 ms, vàng < 1 s, đỏ ≥ 1 s | Cập nhật liên tục |
| "Mạng đang trễ" | RTT ≥ 1 s | Chỉ báo lại khi RTT đã xuống dưới 70% ngưỡng và cách lần trước ≥ 30 s |
| "Server chưa phản hồi" | Một request chờ quá 3 s | 15 s |
| "Mạng đang mất gói" | ≥ 2 event bị gửi lại hoặc hụt số trong 10 s | 30 s |
| "Mất kết nối" / "Đã kết nối lại" | Socket đứt / nối lại xong | Thông báo dính, cập nhật tại chỗ |

v1.2.1 bỏ cảnh báo "có thể trả giá không kịp" của v1.2, vì 1 giây ân hạn ở server đã giải
quyết đúng trường hợp đó. Sau `E_BID_TOO_LOW` client điền sẵn giá tối thiểu và tự hỏi
`TIME_LEFT`, nên người dùng thấy giá, người dẫn và đồng hồ mới ngay.

**Giả lập mạng chậm để demo.** `--fake-delay-ms` chỉ làm chậm request (kể cả `PING`), không
làm chậm `ACK`, và không bao giờ ngủ trong luồng mạng: request được xếp lịch gửi sau. Nhờ vậy
trễ lớn không khiến server đóng kết nối vì thiếu `ACK`.

## 7. Chống lạm dụng và an toàn dữ liệu (v1.2.1)

| Rủi ro | Cách chặn |
|---|---|
| Tạo hàng trăm tài khoản | 20 tài khoản mới mỗi IP mỗi giờ |
| Đoán mật khẩu | Sai 5 lần liên tiếp thì khóa đăng nhập 30 giây; một kết nối sai 10 lần thì bị đóng |
| Một người chiếm hết 200 phòng | Tối đa 3 phòng chưa kết thúc mỗi người (`E_LIMIT`) |
| Mở hàng nghìn kết nối | Tối đa 32 kết nối cùng lúc mỗi IP |
| Dồn request | Xô token 200, hồi 40 token mỗi giây; `ACK` và `PING` không tốn token |
| Hai server cùng ghi một thư mục dữ liệu | `flock()` trên `data/server.lock`; server thứ hai in lỗi và thoát |

Ring buffer event mỗi phòng tăng lên 1.024 (chat làm phòng sinh nhiều event hơn) và gửi lại
theo lô 32 event, để một client chậm không làm đầy send buffer trong một lần.

## 8. Kiểm thử

- `tests/oap_test.py`: các phần "v1.2: CHAT", "v1.2: TIME_LEFT và AUTO_BID", "v1.2.1: auto-bid
  hòa trần, sang phòng khác", "v1.2.1: chống lạm dụng", "v1.2.1: chủ phòng kết thúc phòng",
  và với `--slow` thêm gia hạn do auto-bid và 1 giây ân hạn. Chạy cả bản AddressSanitizer.
- Thuật toán nén auto-bid được đối chiếu với mô phỏng từng bước +10.000: ngoài các ca hòa trần
  (cố ý khác, mục 3), giá cuối, người dẫn và người bị loại khớp nhau.
- `tests/test_client_logic.py`: `NetworkMonitor` với đồng hồ giả, escape của `protocol.py`.
- `tests/test_gui_smoke.py`, `tests/test_net_thread.py`: giao diện chạy offscreen, luồng mạng
  với server giả.
- Kịch bản chạy tay: `DEMO_V1.2.md`.

## 9. Giới hạn đã biết

- Phòng đang chạy không tiếp tục sau khi server khởi động lại (P17); auto-bid và lịch sử chat
  chỉ nằm trong RAM.
- Chưa có hàm kiểm tra bất biến (`DATA_MODEL.md` mục 9) chạy tự động sau mỗi lệnh.
- Tìm theo khung giờ và thống kê lịch sử vẫn còn mở (`PROTOCOL.md` mục 14).
