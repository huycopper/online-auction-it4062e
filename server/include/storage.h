#ifndef STORAGE_H
#define STORAGE_H

/* Đọc ghi các file trong data/ (DATA_MODEL.md mục 4–6) */

#include <time.h>

#include "model.h"

int  storage_init(const char *dir);       /* tạo thư mục nếu chưa có */
int  storage_load(void);                  /* đọc file vào RAM, dọn phiên đấu dở */

/* Ghi lại cả file: ghi ra .tmp rồi rename(). Lỗi thì ghi [ERROR] vào log. */
void storage_save_users(void);
void storage_save_rooms(void);
void storage_save_items(void);
void storage_save_meta(void);

/* bids.txt chỉ ghi nối tiếp */
void storage_append_bid(time_t ts, int item_id, const char *user, money_t amount, const char *kind);

/* Các item_id (không trùng) mà user đã có lượt BID hoặc BUYNOW hợp lệ. Trả số phần tử. */
int  storage_bid_items(const char *user, int *ids, int max);

#endif
