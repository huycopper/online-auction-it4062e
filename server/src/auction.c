#include "auction.h"

#include <stdio.h>
#include <string.h>

#include "autobid.h"
#include "dispatch.h"
#include "event.h"
#include "item.h"
#include "log.h"
#include "net.h"
#include "room.h"
#include "storage.h"

/* v1.2.1: làm tròn xuống, để client không bao giờ thấy nhiều giờ hơn thực tế */
int auction_seconds_left(int item_id, msec_t now)
{
    int ii = item_find(item_id);
    msec_t d;

    if (ii < 0 || items[ii].status != ITEM_ACTIVE)
        return 0;
    d = items[ii].deadline - now;
    return d > 0 ? (int)(d / 1000) : 0;
}

/* item_id|name|desc|start_price|buynow_price|current_price|leader (chưa có <seconds_left>) */
static void put_item_fields(line_t *l, const item_t *it)
{
    line_int(l, it->id);
    line_str(l, it->name);
    line_str(l, it->desc);
    line_int(l, it->start_price);
    line_int(l, it->buynow_price);
    line_int(l, it->price);
    line_str(l, it->leader[0] ? it->leader : "-");
}

void auction_send_snapshot(int ci, int ri)
{
    int ii = item_find(rooms[ri].active_item);
    line_t l;

    if (ii < 0)
        return;
    line_begin(&l, "EVT_ITEM_START");
    line_int(&l, 0);                    /* ev_seq = 0: ảnh chụp, không thuộc dãy số, không ACK */
    line_int(&l, rooms[ri].id);
    put_item_fields(&l, &items[ii]);
    line_int(&l, auction_seconds_left(items[ii].id, clock_ms()));
    net_send(ci, &l);
}

/* Đưa món PENDING có id nhỏ nhất lên sàn. Hết hàng đợi thì phòng kết thúc. */
static void start_next(int ri)
{
    room_t *r = &rooms[ri];
    item_t *it = NULL;
    line_t l;
    int i;

    for (i = 0; i < n_items && !it; i++)
        if (items[i].room_id == r->id && items[i].status == ITEM_PENDING)
            it = &items[i];

    if (!it) {
        r->status = ROOM_FINISHED;
        r->active_item = 0;
        storage_save_rooms();           /* chốt trước, báo sau */
        log_info("room=%d auction end", r->id);
        event_begin(&l, ri, "EVT_AUCTION_END");
        event_commit(ri, &l, 0, 0);
        return;
    }

    it->status = ITEM_ACTIVE;
    it->price = it->start_price;
    it->leader[0] = '\0';
    it->deadline = clock_ms() + (msec_t)it->duration_sec * 1000;
    it->warned = 0;
    r->active_item = it->id;
    storage_save_items();
    log_info("room=%d item=%d start duration=%d", r->id, it->id, it->duration_sec);

    event_begin(&l, ri, "EVT_ITEM_START");
    put_item_fields(&l, it);
    event_commit(ri, &l, it->id, 1);
}

/*
 * Hết giờ: có người trả giá thì bán, không thì UNSOLD. Rồi món kế tiếp, trừ khi then_next = 0
 * (v1.2.1: chủ phòng kết thúc phòng bằng CLOSE_ROOM, món đang đấu được chốt như hết giờ).
 */
static void close_item_ex(int ri, int ii, time_t now, int then_next)
{
    room_t *r = &rooms[ri];
    item_t *it = &items[ii];
    line_t l;

    it->ended_at = now;
    r->active_item = 0;
    autobid_clear_item(it->id);
    if (it->leader[0]) {
        it->status = ITEM_SOLD;
        it->reason = REASON_AUCTION;
        storage_save_items();
        log_info("room=%d item=%d sold price=%lld winner=%s reason=AUCTION", r->id, it->id,
                 it->price, it->leader);
        event_begin(&l, ri, "EVT_ITEM_SOLD");
        line_int(&l, it->id);
        line_int(&l, it->price);
        line_str(&l, it->leader);
        line_str(&l, "AUCTION");
    } else {
        it->status = ITEM_UNSOLD;
        it->price = it->start_price;
        storage_save_items();
        log_info("room=%d item=%d unsold", r->id, it->id);
        event_begin(&l, ri, "EVT_ITEM_UNSOLD");
        line_int(&l, it->id);
    }
    event_commit(ri, &l, 0, 0);
    if (then_next)
        start_next(ri);
}

static void close_item(int ri, int ii, time_t now)
{
    close_item_ex(ri, ii, now, 1);
}

/* Mua ngay: bán luôn với giá buynow_price. Response đi trước event (P6). */
static void sell_now(int ci, int ri, int ii, time_t now)
{
    room_t *r = &rooms[ri];
    item_t *it = &items[ii];
    const char *me = clients[ci].username;
    line_t l;

    it->price = it->buynow_price;
    snprintf(it->leader, sizeof it->leader, "%s", me);
    it->status = ITEM_SOLD;
    it->reason = REASON_BUYNOW;
    it->ended_at = now;
    r->active_item = 0;
    autobid_clear_item(it->id);
    storage_append_bid(now, it->id, me, it->price, "BUYNOW");
    storage_save_items();
    log_info("room=%d item=%d sold price=%lld winner=%s reason=BUYNOW", r->id, it->id, it->price, me);

    line_begin(&l, "OK_BUY_NOW");
    line_int(&l, it->id);
    line_int(&l, it->price);
    reply(ci, &l);

    event_begin(&l, ri, "EVT_ITEM_SOLD");
    line_int(&l, it->id);
    line_int(&l, it->price);
    line_str(&l, me);
    line_str(&l, "BUYNOW");
    event_commit(ri, &l, 0, 0);
    start_next(ri);
}

/*
 * Kiểm tra chung của BID và BUY_NOW: E_NOT_IN_ROOM → E_ROOM_STATE → E_ITEM_CLOSED.
 * Trả chỉ số món đang đấu, hoặc -1 sau khi đã trả lỗi.
 */
int auction_floor_item(int ci, int item_id, int *ri_out, time_t now)
{
    const client_t *c = &clients[ci];
    int ri, ii;

    if (!c->room_id) {
        reply_err(ci, "E_NOT_IN_ROOM", "You are not in a room");
        return -1;
    }
    ri = room_find(c->room_id);
    if (ri < 0 || rooms[ri].status != ROOM_RUNNING) {
        reply_err(ci, "E_ROOM_STATE", "Auction is not running");
        return -1;
    }
    ii = item_find(item_id);
    if (ii < 0 || items[ii].room_id != rooms[ri].id || items[ii].status != ITEM_ACTIVE) {
        reply_err(ci, "E_ITEM_CLOSED", "Item is no longer on the floor");
        return -1;
    }
    /*
     * P12 + v1.2.1: xét theo LÚC LƯỢT GIÁ TỚI SERVER (net_arrival_ms), không theo lúc server rảnh
     * để xử lý nó, và cho thêm BID_GRACE_MS sau khi đồng hồ mọi người về 0 để bù độ trễ mạng.
     * Tới sau mốc đó thì chốt món trước, rồi mới báo lỗi.
     */
    if (net_arrival_ms(ci) >= items[ii].deadline + BID_GRACE_MS) {
        close_item(ri, ii, now);
        reply_err(ci, "E_ITEM_CLOSED", "Item is no longer on the floor");
        return -1;
    }
    *ri_out = ri;
    return ii;
}

void auction_cmd_start(int ci, char **f, int nf)
{
    int room_id, ri, i, has_item = 0;
    room_t *r;
    line_t l;

    (void)nf;
    if (proto_parse_int(f[1], 0, 2147483647, &room_id) < 0) {
        reply_err(ci, "E_INVALID", "room_id must be a number");
        return;
    }
    ri = room_find(room_id);
    if (ri < 0) {
        reply_err(ci, "E_NOT_FOUND", "Room not found");
        return;
    }
    r = &rooms[ri];
    if (strcmp(r->owner, clients[ci].username) != 0) {
        reply_err(ci, "E_PERMISSION", "Only the room owner can start");
        return;
    }
    if (r->status != ROOM_WAITING) {
        reply_err(ci, "E_ROOM_STATE", "Room already started");
        return;
    }
    for (i = 0; i < n_items && !has_item; i++)
        has_item = items[i].room_id == room_id && items[i].status == ITEM_PENDING;
    if (!has_item) {
        reply_err(ci, "E_NO_ITEM", "Room has no items");
        return;
    }

    r->status = ROOM_RUNNING;
    storage_save_rooms();
    log_info("room=%d auction start", r->id);
    line_begin(&l, "OK_STARTED");
    reply(ci, &l);
    start_next(ri);
}

/* Đặt giá mới (tay hoặc auto-bid): chốt trước (RAM, bids.txt), báo sau (event) */
void auction_apply_bid(int ri, int ii, const char *user, money_t amount, time_t now,
                       const char *kind)
{
    item_t *it = &items[ii];
    msec_t t = clock_ms();
    int extended = 0;
    line_t l;

    it->price = amount;
    snprintf(it->leader, sizeof it->leader, "%s", user);
    storage_append_bid(now, it->id, user, amount, kind);
    /* v1.2.1: gia hạn đủ 30000 ms. Không giới hạn số lần; chủ phòng dừng phiên bằng CLOSE_ROOM */
    if (it->deadline - t <= (msec_t)EXTEND_SECONDS * 1000) {
        it->deadline = t + (msec_t)EXTEND_SECONDS * 1000;
        it->warned = 1;                 /* P5: không gửi lại EVT_TIME_WARNING */
        extended = 1;
    }

    event_begin(&l, ri, "EVT_NEW_BID");
    line_int(&l, it->id);
    line_int(&l, amount);
    line_str(&l, user);
    event_commit(ri, &l, it->id, 1);
    if (extended) {
        log_info("room=%d item=%d extended seconds_left=%d by=%s", rooms[ri].id, it->id,
                 EXTEND_SECONDS, user);
        event_begin(&l, ri, "EVT_TIME_EXTENDED");
        line_int(&l, it->id);
        event_commit(ri, &l, it->id, 1);
    }
}

void auction_cmd_bid(int ci, char **f, int nf)
{
    const char *me = clients[ci].username;
    int item_id, ri = -1, ii;
    money_t amount;
    time_t now = time(NULL);
    item_t *it;
    line_t l;

    (void)nf;
    if (proto_parse_int(f[1], 1, 2147483647, &item_id) < 0
        || proto_parse_ll(f[2], 1, MAX_PRICE, &amount) < 0) {
        reply_err(ci, "E_INVALID", "item_id must be a number, amount must be 1..10^12");
        return;
    }
    ii = auction_floor_item(ci, item_id, &ri, now);
    if (ii < 0)
        return;
    it = &items[ii];
    if (strcmp(rooms[ri].owner, me) == 0) {
        reply_err(ci, "E_PERMISSION", "Room owner cannot bid");      /* P11 */
        return;
    }
    if (strcmp(it->leader, me) == 0) {
        reply_err(ci, "E_SELF_BID", "You are already the highest bidder");
        return;
    }
    if (amount < it->price + MIN_INCREMENT) {
        char msg[64];

        snprintf(msg, sizeof msg, "Minimum bid is %lld", it->price + MIN_INCREMENT);
        reply_err(ci, "E_BID_TOO_LOW", msg);
        return;
    }
    if (it->buynow_price > 0 && amount >= it->buynow_price) {
        sell_now(ci, ri, ii, now);      /* P3: BID ≥ giá mua ngay thì xử lý như BUY_NOW */
        return;
    }

    line_begin(&l, "OK_BID");           /* response đi trước event (P6) */
    line_int(&l, it->id);
    line_int(&l, amount);
    reply(ci, &l);

    auction_apply_bid(ri, ii, me, amount, now, "BID");
    autobid_resolve(ri, ii, now);       /* v1.2: auto-bid của người khác trả hộ ngay */
}

void auction_cmd_buy_now(int ci, char **f, int nf)
{
    int item_id, ri = -1, ii;
    time_t now = time(NULL);
    const item_t *it;

    (void)nf;
    if (proto_parse_int(f[1], 1, 2147483647, &item_id) < 0) {
        reply_err(ci, "E_INVALID", "item_id must be a number");
        return;
    }
    ii = auction_floor_item(ci, item_id, &ri, now);
    if (ii < 0)
        return;
    it = &items[ii];
    if (strcmp(rooms[ri].owner, clients[ci].username) == 0) {
        reply_err(ci, "E_PERMISSION", "Room owner cannot buy");
        return;
    }
    if (it->buynow_price == 0 || it->price >= it->buynow_price) {
        reply_err(ci, "E_NO_BUYNOW", "Buy-now is not available for this item");
        return;
    }
    sell_now(ci, ri, ii, now);
}

/*
 * CLOSE_ROOM (v1.2.1): chủ phòng kết thúc phòng bất cứ lúc nào, không cần đang ở trong phòng.
 * Món đang đấu được chốt ngay như khi hết giờ (có người dẫn thì bán cho người dẫn với giá hiện
 * tại, không thì UNSOLD). Các món còn chờ thành UNSOLD. Phòng FINISHED, EVT_AUCTION_END.
 * Thứ tự: OK_ROOM_CLOSED → (EVT_ITEM_SOLD | EVT_ITEM_UNSOLD) → EVT_AUCTION_END.
 */
void auction_cmd_close_room(int ci, char **f, int nf)
{
    int room_id, ri, ii, i, unsold = 0;
    time_t now = time(NULL);
    room_t *r;
    line_t l;

    (void)nf;
    if (proto_parse_int(f[1], 0, 2147483647, &room_id) < 0) {
        reply_err(ci, "E_INVALID", "room_id must be a number");
        return;
    }
    ri = room_find(room_id);
    if (ri < 0) {
        reply_err(ci, "E_NOT_FOUND", "Room not found");
        return;
    }
    r = &rooms[ri];
    if (strcmp(r->owner, clients[ci].username) != 0) {
        reply_err(ci, "E_PERMISSION", "Only the room owner can close the room");
        return;
    }
    if (r->status == ROOM_FINISHED) {
        reply_err(ci, "E_ROOM_STATE", "Room has finished");
        return;
    }

    line_begin(&l, "OK_ROOM_CLOSED");   /* response đi trước event (P6) */
    line_int(&l, r->id);
    reply(ci, &l);
    log_info("room=%d closed by owner status=%s", r->id, room_status_name(r->status));

    ii = r->status == ROOM_RUNNING ? item_find(r->active_item) : -1;
    if (ii >= 0 && items[ii].status == ITEM_ACTIVE)
        close_item_ex(ri, ii, now, 0);
    for (i = 0; i < n_items; i++)
        if (items[i].room_id == r->id && items[i].status == ITEM_PENDING) {
            items[i].status = ITEM_UNSOLD;
            items[i].price = items[i].start_price;
            items[i].ended_at = now;
            unsold++;
        }
    if (unsold)
        storage_save_items();
    r->status = ROOM_FINISHED;
    r->active_item = 0;
    storage_save_rooms();               /* chốt trước, báo sau */
    log_info("room=%d auction end (closed by owner, %d queued items unsold)", r->id, unsold);
    event_begin(&l, ri, "EVT_AUCTION_END");
    event_commit(ri, &l, 0, 0);
}

/* TIME_LEFT (v1.2): client bấm "Làm mới" để lấy số giây còn lại theo đồng hồ server */
void auction_cmd_time_left(int ci, char **f, int nf)
{
    msec_t now_ms, left_ms;
    const item_t *it;
    int ri, ii;
    line_t l;

    (void)f;
    (void)nf;
    if (!clients[ci].room_id) {
        reply_err(ci, "E_NOT_IN_ROOM", "You are not in a room");
        return;
    }
    ri = room_find(clients[ci].room_id);
    ii = ri >= 0 ? item_find(rooms[ri].active_item) : -1;
    if (ri < 0 || rooms[ri].status != ROOM_RUNNING || ii < 0 || items[ii].status != ITEM_ACTIVE) {
        reply_err(ci, "E_ROOM_STATE", "Auction is not running");
        return;
    }
    it = &items[ii];
    /* Không đóng món ở đây dù đã quá giờ: trả 0, auction_tick() ngay sau đó sẽ chốt */
    now_ms = clock_ms();
    left_ms = it->deadline - now_ms;
    if (left_ms < 0)
        left_ms = 0;

    line_begin(&l, "OK_TIME_LEFT");
    line_int(&l, rooms[ri].id);
    line_int(&l, it->id);
    line_int(&l, auction_seconds_left(it->id, now_ms));
    line_int(&l, left_ms);
    line_int(&l, it->price);
    line_str(&l, it->leader[0] ? it->leader : "-");
    reply(ci, &l);
}

void auction_tick(msec_t now_ms)
{
    time_t now = time(NULL);            /* chỉ để ghi ended_at */
    int ri;

    for (ri = 0; ri < n_rooms; ri++) {
        room_t *r = &rooms[ri];
        item_t *it;
        int ii;
        line_t l;

        if (r->status != ROOM_RUNNING || !r->active_item)
            continue;
        ii = item_find(r->active_item);
        if (ii < 0)
            continue;
        it = &items[ii];
        if (now_ms >= it->deadline + BID_GRACE_MS) {      /* v1.2.1: hết cả thời gian ân hạn */
            close_item(ri, ii, now);
            continue;
        }
        if (!it->warned && it->deadline - now_ms <= (msec_t)WARN_SECONDS * 1000) {
            it->warned = 1;
            log_info("room=%d item=%d warning seconds_left=%d", r->id, it->id,
                     auction_seconds_left(it->id, now_ms));
            event_begin(&l, ri, "EVT_TIME_WARNING");
            line_int(&l, it->id);
            event_commit(ri, &l, it->id, 1);
        }
    }
}

msec_t auction_next_wakeup(void)
{
    msec_t best = 0;
    int ri;

    for (ri = 0; ri < n_rooms; ri++) {
        const room_t *r = &rooms[ri];
        int ii;
        msec_t t;

        if (r->status != ROOM_RUNNING || !r->active_item)
            continue;
        ii = item_find(r->active_item);
        if (ii < 0)
            continue;
        t = items[ii].warned ? items[ii].deadline + BID_GRACE_MS
                             : items[ii].deadline - (msec_t)WARN_SECONDS * 1000;
        if (!best || t < best)
            best = t;
    }
    return best;
}
