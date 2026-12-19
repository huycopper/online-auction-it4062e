# Kịch bản demo v1.2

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
4. `chi` bật auto-bid trần 850.000 → chỉ 1–2 dòng giá mới, `binh` thắng ở 860.000; `chi`
   thấy cảnh báo đỏ "Auto-bid đã dừng: giá đã vượt trần của bạn".
5. `anh` (chủ phòng) không bật được auto-bid, ô bị tắt.
6. `binh` bấm Rời phòng → hỏi xác nhận "Rời phòng sẽ hủy auto-bid".

## 3. Làm mới thời gian

1. Trên một cửa sổ bấm "⟳ Làm mới thời gian" (hoặc F5) → nhãn hiện
   "Server: còn N giây (lúc hh:mm:ss, ping x ms)"; nếu đồng hồ máy lệch ≥ 0,5 giây thì thêm
   "đồng hồ máy bạn lệch … giây, đã chỉnh".
2. Bấm liên tục: nút tắt trong lúc chờ nên không dồn request.

## 4. Cảnh báo mạng trễ

1. `dung` (đã chạy với `--fake-delay-ms 1500`) thấy ngay thông báo cam "Mạng đang trễ" ở góc
   phải trên, ô Ping đổi màu đỏ.
2. Khi món còn dưới 10 giây, `dung` thấy thông báo đỏ "Có thể trả giá không kịp" một lần;
   thông báo không chặn việc gõ số tiền và bấm Trả giá.
3. Tắt server (Ctrl+C) → thông báo đỏ dính "Mất kết nối"; bật lại → "Đã kết nối lại".

## 5. Log

Mở `data/server.log`: có `CHAT len=…`, `autobid set …`, `autobid by=… amount=…`, và không có
nội dung chat. `data/bids.txt` có các dòng kind `AUTO`.
