#ifndef AUCTION_H
#define AUCTION_H

/* START_AUCTION, BID, BUY_NOW và đồng hồ 30 giây (PROTOCOL.md mục 7) */

#include <time.h>

#include "clock.h"
#include "model.h"

void auction_cmd_start(int ci, char **f, int nf);
void auction_cmd_bid(int ci, char **f, int nf);
void auction_cmd_buy_now(int ci, char **f, int nf);
void auction_cmd_time_left(int ci, char **f, int nf);   /* v1.2: TIME_LEFT */
void auction_cmd_close_room(int ci, char **f, int nf);  /* v1.2.1: CLOSE_ROOM */

/*
 * Dùng chung với autobid.c (v1.2).
 * auction_floor_item: E_NOT_IN_ROOM → E_ROOM_STATE → E_ITEM_CLOSED (kể cả P12). Trả chỉ số món
 *   đang đấu, hoặc -1 sau khi đã trả lỗi.
 * auction_apply_bid: đặt giá, ghi bids.txt (kind "BID" hoặc "AUTO"), gia hạn, EVT_NEW_BID.
 *   Chỉ gọi sau khi mọi kiểm tra đã qua và OK_* đã được gửi.
 */
int  auction_floor_item(int ci, int item_id, int *ri_out, time_t now);
void auction_apply_bid(int ri, int ii, const char *user, money_t amount, time_t now,
                       const char *kind);

void   auction_tick(msec_t now);          /* cảnh báo 30 giây, hết giờ thì chốt món */
msec_t auction_next_wakeup(void);         /* mốc clock_ms() gần nhất cần thức dậy, 0 nếu không có */
int    auction_seconds_left(int item_id, msec_t now);   /* làm tròn xuống (v1.2.1) */

/* EVT_ITEM_START|0|... gửi riêng người vừa vào phòng đang RUNNING (ảnh chụp, mục 5) */
void auction_send_snapshot(int ci, int ri);

#endif
