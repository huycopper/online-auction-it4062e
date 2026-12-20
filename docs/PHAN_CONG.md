# Phân công

Nhóm 04 giữ cách chia đã trình bày ở Checkpoint 1: ba người, ba khối của kiến trúc. Mỗi
người 8 điểm lõi, mỗi dòng điểm và mỗi file chỉ thuộc một người. Thay đổi duy nhất so với
Checkpoint 1: `CREATE_ROOM` và `LIST_ROOMS` (2 điểm) chuyển từ Minh sang Hòa, vì màn hình
sảnh của Hòa dùng đúng hai lệnh này. Hai lệnh được tách khỏi `room.c` sang `lobby.c`.

Bảng này khớp với hai slide "Task allocation" trong
[`final slide/Group04_Online_Auction_Final.pptx`](final%20slide/Group04_Online_Auction_Final.pptx).

---

## 1. Ai làm gì

| | **Đồng Đại Huy** | **Hồ Ngọc Minh** | **Nguyễn Việt Hòa** |
|---|---|---|---|
| Khối | Server core | Server business logic | Client và module vật phẩm |
| Nội dung | Vòng `select()`, buffer của từng client, framing. Parser, dispatcher, gửi event cho cả phòng. Tài khoản và phiên đăng nhập. Lưu file, `server.log`, tìm kiếm, lịch sử | Phòng: vào, rời, trạng thái, chủ phòng kết thúc phòng. Kiểm soát truy cập phòng. Hàng đợi vật phẩm. Engine đấu giá: trả giá, mua ngay, đồng hồ 30 giây, hạn chót công bằng | Luồng mạng của client: gửi request, đọc response và event. Màn hình đăng nhập, sảnh, phòng, chủ phòng. Giá, đồng hồ, lỗi và event trên màn hình. Server: tạo và liệt kê phòng, thêm, xóa, liệt kê vật phẩm |
| File | `main.c` `net.c` `proto.c` `dispatch.c` `auth.c` `log.c` `storage.c` `search.c` `event.c`, `model.h` | `room.c` `auction.c` `autobid.c` `clock.c` | `lobby.c` `item.c` `chat.c`, toàn bộ `client/` |
| Khoảng | 1.860 dòng C | 920 dòng C | 350 dòng C + 1.850 dòng Python |

## 2. Điểm theo từng chức năng

Điểm lõi lấy đúng bảng chấm (`DE_BAI.md` mục 2), mỗi dòng xuất hiện đúng một lần. Điểm nâng
cao là nhóm tự ước lượng theo khối lượng công việc.

| Huy | Điểm | Minh | Điểm | Hòa | Điểm |
|---|---|---|---|---|---|
| **Lõi** | | **Lõi** | | **Lõi** | |
| Stream handling | 1 | Kiểm soát truy cập phòng | 1 | Tạo phòng | 1 |
| Socket I/O trên server | 2 | Vào phòng | 2 | Liệt kê phòng | 1 |
| Đăng ký tài khoản | 2 | Trả giá | 2 | Tạo vật phẩm | 2 |
| Đăng nhập và phiên | 2 | Mua ngay | 1 | Xóa vật phẩm | 1 |
| Ghi log | 1 | Cảnh báo 30 giây và gia hạn | 2 | Giao diện đồ họa | 3 |
| **Nâng cao** | | **Nâng cao** | | **Nâng cao** | |
| Không mất event: xác nhận, gửi lại, gửi bù | 3 | Auto-bid | 3 | Chat trong phòng | 1 |
| Tìm kiếm, lịch sử, kết quả phòng | 2 | Hạn chót công bằng, nút làm mới thời gian | 2 | Tự nối lại khi rớt mạng | 2 |
| Giới hạn đăng ký và đăng nhập | 1 | | | Hiện độ trễ mạng (ping) | 1 |
| | | | | **Khác:** slide cuối kỳ và báo cáo | 1 |
| **8 lõi + 6 nâng cao** | **14** | **8 lõi + 5 nâng cao** | **13** | **8 lõi + 4 nâng cao + 1 khác** | **13** |

## 3. Vì sao chia như vậy

1. **Chia theo khối kiến trúc.** Huy giữ phần nền mà mọi lệnh đi qua (mạng, framing,
   dispatcher, tài khoản, lưu file). Minh giữ luật đấu giá. Hòa giữ toàn bộ phía người
   dùng và phần chuẩn bị phòng trước khi đấu.
2. **Mỗi trạng thái phòng chỉ một người ghi dữ liệu** (`PROTOCOL.md` mục 5):

   | Trạng thái phòng | Ai ghi | Ghi gì |
   |---|---|---|
   | `WAITING` | Hòa (`lobby.c`, `item.c`) | tạo phòng, thêm và xóa món |
   | `RUNNING` | Minh (`auction.c`, `autobid.c`) | giá, người dẫn, trạng thái món, kết thúc phòng |
   | `FINISHED` | không ai | chỉ đọc: Huy (`search.c`) lấy lịch sử, kết quả |

3. **Cơ chế không mất event thuộc Huy** vì nó nằm ở tầng gửi (`event.c`, `net.c`): mọi
   event của phòng đều đi qua đây, bất kể module nào tạo ra.

## 4. Ranh giới, để không chồng chéo

1. **Mỗi dòng điểm một chủ, mỗi file một chủ** (bảng mục 1). Muốn sửa file của người khác
   thì nhắn chủ file.
2. **Chức năng có cả server và màn hình:** chủ dòng điểm lo luật và server, Hòa lo màn hình
   (đó là dòng GUI). Thầy hỏi "trả giá thấp quá thì sao" là câu của Minh. Thầy hỏi "giá mới
   hiện lên màn hình bằng cách nào" là câu của Hòa. Thầy hỏi "hai lệnh dính vào nhau trong
   một lần `recv()` thì sao" là câu của Huy.
3. **Chỗ dùng chung có một người giữ:**
   - `model.h` và bảng lệnh trong `dispatch.c`: Huy. Ai thêm lệnh thì chỉ thêm dòng của lệnh đó.
   - `PROTOCOL.md`, `DATA_MODEL.md`: cả nhóm. Đổi luật thì sửa tài liệu trước (`PROTOCOL.md` mục 0).
4. **Kiểm thử:** mỗi người chạy phần test của module mình (`HUONG_DAN_CODE.md` mục 3).
5. **Báo cáo và thuyết trình:** mỗi người viết và trình bày phần mình làm. Hòa ghép slide
   cuối kỳ và báo cáo.
