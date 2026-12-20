#include "autobid.h"

#include <stdio.h>
#include <string.h>

#include "auction.h"
#include "dispatch.h"
#include "item.h"
#include "log.h"

/*
 * Auto-bid chỉ nằm trong RAM (PROTOCOL.md mục 10). Mỗi ô là một cặp (user, item).
 * "order" tăng dần theo lúc đặt, để phân xử khi hai người có cùng mức trần.
 */
typedef struct {
    int     item_id;                /* 0 = ô trống */
    char    user[MAX_USERNAME + 1];
    money_t max;
    long    order;
} autobid_t;

static autobid_t slots[MAX_AUTOBIDS];
static long order_counter;

static autobid_t *find_slot(int item_id, const char *user)
{
    int i;

    for (i = 0; i < MAX_AUTOBIDS; i++)
        if (slots[i].item_id == item_id && strcmp(slots[i].user, user) == 0)
            return &slots[i];
    return NULL;
}

static autobid_t *free_slot(void)
{
    int i;

    for (i = 0; i < MAX_AUTOBIDS; i++)
        if (slots[i].item_id == 0)
            return &slots[i];
    return NULL;
}

void autobid_clear_item(int item_id)
{
    int i;

    for (i = 0; i < MAX_AUTOBIDS; i++)
        if (slots[i].item_id == item_id)
            slots[i].item_id = 0;
}

void autobid_clear_user_other_rooms(const char *user, int room_id)
{
    int i;

    for (i = 0; i < MAX_AUTOBIDS; i++) {
        int ii;

        if (slots[i].item_id == 0 || strcmp(slots[i].user, user) != 0)
            continue;
        ii = item_find(slots[i].item_id);
        if (ii < 0 || items[ii].room_id != room_id) {
            log_info("item=%d autobid cancelled user=%s (joined room %d)", slots[i].item_id, user,
                     room_id);
            slots[i].item_id = 0;
        }
    }
}

void autobid_clear_user_room(const char *user, int room_id)
{
    int i;

    for (i = 0; i < MAX_AUTOBIDS; i++) {
        int ii;

        if (slots[i].item_id == 0 || strcmp(slots[i].user, user) != 0)
            continue;
        ii = item_find(slots[i].item_id);
        if (ii < 0 || items[ii].room_id == room_id)
            slots[i].item_id = 0;
    }
}

/*
 * Chuỗi trả giá qua lại được tính thẳng, không phát từng bước 10000.
 *
 * P = giá hiện tại, L = người đang dẫn, Y = người thách đấu có trần cao nhất.
 * Chạy từng bước thì Y trả P+1*INC, L trả P+2*INC, Y trả P+3*INC, ...
 * Y trả được các bước lẻ <= ky, L (nếu có auto-bid) trả được các bước chẵn <= kx.
 *   ky > kx : L hết trần trước, Y thắng ở bước kx+1          → 1 lượt giá
 *   ngược lại: Y hết trần trước, L thắng ở bước ky+1          → 2 lượt giá (Y rồi L)
 * Kết quả giống hệt chạy từng bước, nhưng chỉ phát 1 hoặc 2 EVT_NEW_BID.
 */
void autobid_resolve(int ri, int ii, time_t now)
{
    int guard;

    for (guard = 0; guard < MAX_AUTOBIDS; guard++) {
        const item_t *it = &items[ii];
        const char *owner = rooms[ri].owner;
        autobid_t *y = NULL, *xl = NULL;
        char leader[MAX_USERNAME + 1], ybidder[MAX_USERNAME + 1];
        money_t p, x, n, m, kx, ky;
        int i;

        if (it->status != ITEM_ACTIVE)
            return;
        p = it->price;
        snprintf(leader, sizeof leader, "%s", it->leader);

        for (i = 0; i < MAX_AUTOBIDS; i++) {
            autobid_t *s = &slots[i];

            if (s->item_id != it->id)
                continue;
            if (strcmp(s->user, leader) == 0) {
                xl = s;
                continue;
            }
            if (s->max < p + MIN_INCREMENT) {       /* bị vượt trần: bỏ */
                log_info("room=%d item=%d autobid exhausted user=%s max=%lld", rooms[ri].id,
                         it->id, s->user, s->max);
                s->item_id = 0;
                continue;
            }
            if (strcmp(s->user, owner) == 0)
                continue;
            if (!y || s->max > y->max || (s->max == y->max && s->order < y->order))
                y = s;
        }
        if (!y)
            return;

        x = (xl && xl->max > p) ? xl->max : p;
        n = (x - p) / MIN_INCREMENT;
        kx = n % 2 == 0 ? n : n - 1;
        m = (y->max - p) / MIN_INCREMENT;
        ky = m % 2 == 1 ? m : m - 1;
        snprintf(ybidder, sizeof ybidder, "%s", y->user);

        /*
         * v1.2.1, luật hòa trần: người thách đấu có trần <= trần của người đang dẫn thì không
         * bao giờ giành được vị trí dẫn. Chạy từng bước thì kết quả còn tùy (y - P) / INC chẵn
         * hay lẻ; luật này bỏ sự may rủi đó. Y chỉ trả tới bước lẻ j lớn nhất mà L còn đáp
         * được (j <= ky và j + 1 <= kx), L đáp j + 1. Không còn bước nào như vậy thì L giữ
         * nguyên giá, auto-bid của Y vẫn còn (chạy tiếp nếu L hủy hoặc bị vượt).
         */
        if (xl && y->max <= xl->max) {
            money_t j = ky < kx - 1 ? ky : kx - 1;

            if (j < 1)
                return;
            log_info("room=%d item=%d autobid by=%s amount=%lld", rooms[ri].id, it->id, ybidder,
                     p + j * MIN_INCREMENT);
            auction_apply_bid(ri, ii, ybidder, p + j * MIN_INCREMENT, now, "AUTO");
            log_info("room=%d item=%d autobid by=%s amount=%lld", rooms[ri].id, it->id, leader,
                     p + (j + 1) * MIN_INCREMENT);
            auction_apply_bid(ri, ii, leader, p + (j + 1) * MIN_INCREMENT, now, "AUTO");
            continue;
        }

        if (ky > kx) {
            log_info("room=%d item=%d autobid by=%s amount=%lld", rooms[ri].id, it->id, ybidder,
                     p + (kx + 1) * MIN_INCREMENT);
            auction_apply_bid(ri, ii, ybidder, p + (kx + 1) * MIN_INCREMENT, now, "AUTO");
        } else {
            log_info("room=%d item=%d autobid by=%s amount=%lld", rooms[ri].id, it->id, ybidder,
                     p + ky * MIN_INCREMENT);
            auction_apply_bid(ri, ii, ybidder, p + ky * MIN_INCREMENT, now, "AUTO");
            log_info("room=%d item=%d autobid by=%s amount=%lld", rooms[ri].id, it->id, leader,
                     p + (ky + 1) * MIN_INCREMENT);
            auction_apply_bid(ri, ii, leader, p + (ky + 1) * MIN_INCREMENT, now, "AUTO");
        }
    }
}

void autobid_cmd_set(int ci, char **f, int nf)
{
    const char *me = clients[ci].username;
    int item_id, ri = -1, ii;
    money_t max;
    time_t now = time(NULL);
    const item_t *it;
    autobid_t *s;
    line_t l;

    (void)nf;
    if (proto_parse_int(f[1], 1, 2147483647, &item_id) < 0
        || proto_parse_ll(f[2], 1, MAX_PRICE, &max) < 0) {
        reply_err(ci, "E_INVALID", "item_id must be a number, max_amount must be 1..10^12");
        return;
    }
    ii = auction_floor_item(ci, item_id, &ri, now);
    if (ii < 0)
        return;
    it = &items[ii];
    if (strcmp(rooms[ri].owner, me) == 0) {
        reply_err(ci, "E_PERMISSION", "Room owner cannot bid");
        return;
    }
    if (max < it->price + MIN_INCREMENT) {
        char msg[80];

        snprintf(msg, sizeof msg, "Auto-bid limit must be at least %lld", it->price + MIN_INCREMENT);
        reply_err(ci, "E_BID_TOO_LOW", msg);
        return;
    }
    if (it->buynow_price > 0 && max >= it->buynow_price) {
        char msg[96];

        snprintf(msg, sizeof msg, "Auto-bid limit must be below the buy-now price %lld",
                 it->buynow_price);
        reply_err(ci, "E_AUTO_MAX", msg);
        return;
    }

    s = find_slot(it->id, me);
    if (!s) {
        s = free_slot();
        if (!s) {
            reply_err(ci, "E_INTERNAL", "Server is full");
            return;
        }
        s->item_id = it->id;
        snprintf(s->user, sizeof s->user, "%s", me);
        s->order = ++order_counter;
    }
    s->max = max;
    log_info("room=%d item=%d autobid set user=%s max=%lld", rooms[ri].id, it->id, me, max);

    line_begin(&l, "OK_AUTO_BID");
    line_int(&l, it->id);
    line_int(&l, max);
    reply(ci, &l);
    autobid_resolve(ri, ii, now);
}

void autobid_cmd_cancel(int ci, char **f, int nf)
{
    int item_id;
    autobid_t *s;
    line_t l;

    (void)nf;
    if (proto_parse_int(f[1], 1, 2147483647, &item_id) < 0) {
        reply_err(ci, "E_INVALID", "item_id must be a number");
        return;
    }
    s = find_slot(item_id, clients[ci].username);
    if (!s) {
        reply_err(ci, "E_NOT_FOUND", "No auto-bid for this item");
        return;
    }
    s->item_id = 0;
    log_info("item=%d autobid cancelled user=%s", item_id, clients[ci].username);
    line_begin(&l, "OK_AUTO_BID_CANCEL");
    line_int(&l, item_id);
    reply(ci, &l);
}

void autobid_cmd_status(int ci, char **f, int nf)
{
    int item_id;
    const autobid_t *s;
    line_t l;

    (void)nf;
    if (proto_parse_int(f[1], 1, 2147483647, &item_id) < 0) {
        reply_err(ci, "E_INVALID", "item_id must be a number");
        return;
    }
    s = find_slot(item_id, clients[ci].username);
    line_begin(&l, "OK_AUTO_BID_STATUS");
    line_int(&l, item_id);
    line_int(&l, s ? s->max : 0);
    reply(ci, &l);
}
