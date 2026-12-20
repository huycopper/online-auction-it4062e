#ifndef CLOCK_H
#define CLOCK_H

/*
 * Đồng hồ đơn điệu (CLOCK_MONOTONIC) tính bằng mili giây, cho mọi hẹn giờ của server:
 * deadline đấu giá, gửi lại event, im lặng, đóng kết nối, chống spam.
 * Đồng hồ này không nhảy khi NTP chỉnh giờ hay WSL thức dậy sau khi máy ngủ.
 * time(NULL) chỉ còn dùng cho mốc thời gian ghi file, log và gửi cho client để hiển thị.
 */

typedef long long msec_t;

msec_t clock_ms(void);

#endif
