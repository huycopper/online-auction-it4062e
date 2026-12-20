#ifndef NET_H
#define NET_H

/*
 * Vòng select(), accept, recv/send buffer và đóng kết nối.
 * Framing theo PROTOCOL.md mục 1, đóng kết nối theo mục 11.
 */

#include <signal.h>
#include <stddef.h>

#include "clock.h"
#include "proto.h"

int  net_init(int port);
void net_set_relaxed(int on);             /* --nc: không đóng kết nối vì im lặng */
void net_run(volatile sig_atomic_t *stop);
void net_shutdown(void);                  /* EVT_KICKED|server shutdown cho tất cả */

void net_send(int ci, const line_t *l);   /* thêm '\n' rồi đưa vào send buffer */
void net_send_text(int ci, const char *text, size_t len);

void net_close_after_flush(int ci);       /* dọn phiên ngay, đóng socket khi đã gửi hết */
void net_kill(int ci, const char *why);   /* đóng ở cuối vòng lặp hiện tại */

const char *net_src(int ci);

/*
 * v1.2.1: mốc clock_ms() lúc dữ liệu của request đang xử lý tới server. Nếu select() trả về
 * ngay (dữ liệu đã chờ sẵn trong lúc server bận vòng trước) thì là lúc gọi select(), không phải
 * lúc server rảnh để đọc. Luôn >= thời điểm tới thật, nên client không lợi dụng được.
 */
msec_t net_arrival_ms(int ci);              /* "fd=5 127.0.0.1:51234 user=binh" để ghi log */

#endif
