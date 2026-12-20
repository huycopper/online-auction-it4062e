# Kịch bản demo v1.2.1

Chuẩn bị: server trong WSL, bốn cửa sổ client. Tên đăng nhập phải từ 3 ký tự.

```bash
# WSL, từ thư mục gốc repo
make -C server && ./server/build/server 5500 ./data
```

```powershell
# Windows, mỗi lệnh một cửa sổ (Dũng chạy mạng chậm giả lập)
cd client
.venv\Scripts\python -m auction_client --port 5500                         # anh (chủ phòng)
.venv\Scripts\python -m auction_client --port 5500                         # binh
.venv\Scripts\python -m auction_client --port 5500                         # chi
.venv\Scripts\python -m auction_client --port 5500 --fake-delay-ms 1500    # dung
```

Đăng ký bốn tài khoản `anh`, `binh`, `chi`, `dung` (mật khẩu tùy ý) ở lần đầu.

## 1. Chat trong phòng

1. `anh` tạo phòng "Do co Ha Noi", `binh` và `chi` vào phòng, chat chào nhau.
2. Gõ thử `a|b <b>đậm</b> \ tiếng Việt` → hiện đúng nguyên văn, không thành chữ đậm.
3. `chi` gửi nhanh 6 tin liên tiếp → tin thứ 6 báo "gửi quá nhanh", nội dung được trả lại ô nhập.
4. `dung` vào phòng muộn → thấy ngay các tin cũ (mờ hơn) ở khung chat.

## 2. Auto-bid

1. `anh` thêm món "Binh gom" (khởi điểm 500.000, mua ngay 3.000.000, 120 giây) và "Dong ho"
   rồi bấm Bắt đầu đấu giá.
2. `binh` nhập trần 900.000, bấm "Bật tự động" → giá nhảy ngay lên 510.000 của `binh`.
3. `chi` trả tay 600.000 → `binh` được trả hộ 610.000 ngay (log ghi "auto-bid trả hộ").
4. `chi` bật auto-bid trần 850.000 → đúng 2 dòng giá mới (`chi` 840.000 rồi `binh` 850.000),
   `binh` dẫn ở 850.000; `chi`
   thấy cảnh báo đỏ "Auto-bid đã dừng: giá đã vượt trần của bạn".
5. `anh` (chủ phòng) không bật được auto-bid, ô bị tắt.
6. `binh` bấm Rời phòng → hỏi xác nhận "Rời phòng sẽ hủy auto-bid".

7. (v1.2.1) `chi` bật auto-bid trần đúng bằng trần còn lại của `binh` → `binh` vẫn dẫn: hòa
   trần thì người đang dẫn thắng.

## 3. Làm mới thời gian

1. Trên một cửa sổ bấm "⟳ Làm mới thời gian" (hoặc F5) → nhãn hiện
   "Server: còn N giây (lúc hh:mm:ss, ping x ms)"; nếu đồng hồ máy lệch ≥ 0,5 giây thì thêm
   "đồng hồ máy bạn lệch … giây, đã chỉnh".
2. Bấm liên tục: nút tắt trong lúc chờ nên không dồn request.

## 4. Cảnh báo mạng trễ

1. `dung` (đã chạy với `--fake-delay-ms 1500`) thấy ngay thông báo cam "Mạng đang trễ" ở góc
   phải trên, huy hiệu Ping đổi màu đỏ (xanh dưới 300 ms, vàng dưới 1 giây, đỏ từ 1 giây).
   Thông báo không chặn việc gõ số tiền và bấm Trả giá.
2. `binh` (mạng thường) trả giá ngay khi đồng hồ vừa về 0 và hiện "Đang chốt…": lượt vẫn được
   tính vì tới server trong 1 giây ân hạn, món được gia hạn về 30 giây.
3. Tắt server (Ctrl+C) → thông báo đỏ dính "Mất kết nối"; bật lại → "Đã kết nối lại".

## 5. Chủ phòng kết thúc phòng và chống bấm nhầm (v1.2.1)

1. Trong 30 giây cuối, `binh` và `chi` trả tay luân phiên, mỗi lượt gia hạn về 30 giây. `anh`
   (chủ phòng) bấm «Kết thúc phòng» → hộp thoại nói món sẽ bán cho người đang dẫn với giá hiện
   tại → đồng ý: món bán ngay, các món còn chờ không bán, phòng «Đã kết thúc».
2. `chi` gõ vào ô trả giá một số ≥ giá mua ngay rồi bấm Trả giá → hộp thoại hỏi "Lượt này sẽ MUA
   NGAY…". Gõ thừa một số 0 (gấp hơn 10 lần giá hiện tại) → hộp thoại hỏi lại.
3. `chi` trả một giá thấp hơn giá vừa có người trả → lỗi "giá quá thấp", ô số tiền tự điền giá
   tối thiểu mới, giá và đồng hồ cập nhật ngay.
4. Chạy server thứ hai trỏ vào cùng `./data` → in "Another server is already using data dir" và
   thoát, dữ liệu không bị ghi đè.

## 6. Log

Mở `data/server.log`: có `CHAT len=…`, `autobid set …`, `autobid by=… amount=…`, và không có
nội dung chat. `data/bids.txt` có các dòng kind `AUTO`.
