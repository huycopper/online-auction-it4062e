#ifndef AUCTION_H
#define AUCTION_H

/* START_AUCTION, BID, BUY_NOW và đồng hồ 30 giây (PROTOCOL.md mục 7) */

#include <time.h>

void auction_cmd_start(int ci, char **f, int nf);
void auction_cmd_bid(int ci, char **f, int nf);
void auction_cmd_buy_now(int ci, char **f, int nf);

void   auction_tick(time_t now);          /* cảnh báo 30 giây, hết giờ thì chốt món */
time_t auction_next_wakeup(void);         /* mốc gần nhất cần thức dậy, 0 nếu không có */
int    auction_seconds_left(int item_id, time_t now);

/* EVT_ITEM_START|0|... gửi riêng người vừa vào phòng đang RUNNING (ảnh chụp, mục 5) */
void auction_send_snapshot(int ci, int ri);

#endif
