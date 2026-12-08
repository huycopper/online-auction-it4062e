# Phân công

Nhóm trưởng chốt lại ngày 08/12/2026: **mỗi người 8 điểm lõi**, mỗi dòng điểm và mỗi file
chỉ thuộc một người. So với bản ngày 06/12 có hai thay đổi:

1. `CREATE_ROOM` và `LIST_ROOMS` (2 điểm) chuyển từ Minh sang Hòa. Hai lệnh này được tách
   khỏi `room.c` sang file mới `lobby.c`.
2. Huy và Minh đổi phần cho nhau: Huy nhận phần trong phòng đấu giá, Minh nhận phần kết
   nối và tài khoản. Việc nhóm trưởng (tài liệu, file test, review) vẫn là của Huy.

---

## 1. Ai làm gì

| | **Huy** | **Minh** | **Hòa** |
|---|---|---|---|
| Mảng | Trong phòng đấu giá | Kết nối và tài khoản | Sảnh, vật phẩm và giao diện |
| Dòng điểm lõi (`DE_BAI.md` mục 2) | Kiểm soát truy cập phòng 1<br>Vào phòng 2<br>Trả giá 2<br>Mua ngay 1<br>Cảnh báo 30 giây và gia hạn 2 | Stream handling 1<br>Socket I/O 2<br>Đăng ký, quản lý tài khoản 2<br>Đăng nhập, quản lý phiên 2<br>Ghi log 1 | Tạo phòng 1<br>Liệt kê phòng 1<br>Tạo vật phẩm 2<br>Xóa vật phẩm 1<br>GUI 3 |
| **Cộng** | **8** | **8** | **8** |
| Nâng cao đã có | Cả phòng nhận đủ event: `ev_seq`, ACK, gửi lại, gửi bù | Tìm kiếm, lịch sử, kết quả phòng | Client tự nối lại khi rớt mạng: PING, đăng nhập lại, vào lại phòng |
| Nâng cao làm thêm, nếu kịp | Auto-bid (v1.2) | Tìm theo khung giờ (P14) | Chat trong phòng (v1.2) |
| File | `room.c` (vào, rời phòng) `auction.c` `event.c` `storage.c` | `main.c` `net.c` `proto.c` `dispatch.c` `auth.c` `log.c` `search.c` | `lobby.c` (tạo, liệt kê phòng) `item.c`, toàn bộ `client/` |
| Khoảng | 1.070 dòng C | 1.160 dòng C | 230 dòng C + 1.210 dòng Python |

Cộng lại 8 + 8 + 8 = 24 điểm lõi, mỗi dòng trong `DE_BAI.md` mục 2 xuất hiện đúng một lần.

## 2. Vì sao chia như vậy

1. **Chia theo chặng đi của người dùng.** Kết nối và đăng nhập (Minh) → ở sảnh, tạo phòng,
   chuẩn bị món (Hòa) → vào phòng và đấu giá (Huy). Mỗi người giải thích trọn một chặng.
2. **Mỗi trạng thái phòng chỉ một người ghi dữ liệu** (`PROTOCOL.md` mục 6):

   | Trạng thái phòng | Ai ghi | Ghi gì |
   |---|---|---|
   | `WAITING` | Hòa (`lobby.c`, `item.c`) | tạo phòng, thêm và xóa món |
   | `RUNNING` | Huy (`auction.c`) | giá, người dẫn, trạng thái món |
   | `FINISHED` | không ai | chỉ đọc: Minh (`search.c`) lấy lịch sử, kết quả |

3. **`CREATE_ROOM`, `LIST_ROOMS` về Hòa** vì Hòa đã làm màn hình sảnh dùng đúng hai lệnh
   này. Huy giữ `JOIN_ROOM`, vì vào phòng gắn với gửi bù event (`event.c`) và ảnh chụp
   món đang đấu (`auction.c`), cả hai đều của Huy.
4. **Điểm bằng nhau, số dòng code không bằng nhau.** Hòa nhiều dòng nhất, nhưng phần lớn
   là Python giao diện, dễ đọc hơn C.

## 3. Ranh giới, để không chồng chéo

1. **Mỗi dòng điểm một chủ, mỗi file một chủ** (bảng mục 1). Muốn sửa file của người khác
   thì nhắn chủ file.
2. **Chức năng có cả server và màn hình:** chủ dòng điểm lo luật và server, Hòa lo màn hình
   (đó là dòng GUI). Thầy hỏi "trả giá thấp quá thì sao" là câu của Huy. Thầy hỏi "giá mới
   hiện lên màn hình bằng cách nào" là câu của Hòa.
3. **Chỗ dùng chung có một người giữ:**
   - `model.h` và bảng lệnh trong `dispatch.c`: Minh. Ai thêm lệnh thì chỉ thêm dòng của lệnh đó.
   - `tests/oap_test.py`: Huy. Mỗi người chạy phần test của mình (`HUONG_DAN_CODE.md` mục 3).
   - `PROTOCOL.md`, `DATA_MODEL.md`: Huy duyệt. Đổi luật thì sửa tài liệu trước (`PROTOCOL.md` mục 0).
4. **Chức năng nâng cao làm thêm:** người làm viết cả server lẫn màn hình. Màn hình để trong
   file riêng của người đó (ví dụ `client/auction_client/autobid_box.py`), Hòa chỉ gắn file
   đó vào cửa sổ.

## 4. Việc từ nay đến cuối kỳ

Mỗi người 3 việc. Chỉ có một buổi hẹn chung: **tối Chủ nhật 13/12, online**.

| | Việc 1: đến CN 13/12 | Việc 2: nếu kịp | Việc 3: trước buổi thuyết trình cuối kỳ |
|---|---|---|---|
| **Huy** | Hiểu các file của mình, giảng lại cho nhóm khoảng 10 phút | Auto-bid: chốt luật v1.2 trong `PROTOCOL.md` mục 10 trước | Viết phần báo cáo và phần nói cho 5 dòng điểm + gửi bù event |
| **Minh** | Như trên, với phần của Minh | Tìm theo khung giờ: chốt cách hiểu P14 trong `PROTOCOL.md` trước | Như trên, với 5 dòng điểm + tìm kiếm |
| **Hòa** | Như trên, với phần của Hòa | Chat: `chat.c` và khung chat trong client | Như trên, với 5 dòng điểm + tự nối lại |

Nhóm trưởng (Huy) còn ghép báo cáo và duyệt thay đổi tài liệu. Đó là việc điều phối, không
tính vào điểm của ai.
