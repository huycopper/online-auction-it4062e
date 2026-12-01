#include "room.h"

#include <stdio.h>
#include <string.h>

#include "auction.h"
#include "dispatch.h"
#include "event.h"
#include "net.h"
#include "storage.h"

int room_find(int room_id)
{
    int i;

    for (i = 0; i < n_rooms; i++)
        if (rooms[i].id == room_id)
            return i;
    return -1;
}

/* Thành viên không lưu riêng: là các client có room_id trùng (DATA_MODEL.md mục 2) */
int room_member_count(int room_id)
{
    int i, n = 0;

    for (i = 0; i < MAX_CLIENTS; i++)
        if (clients[i].fd >= 0 && !clients[i].closing && clients[i].room_id == room_id)
            n++;
    return n;
}

int room_item_count(int room_id)
{
    int i, n = 0;

    for (i = 0; i < n_items; i++)
        if (items[i].room_id == room_id)
            n++;
    return n;
}

void room_leave(int ci)
{
    client_t *c = &clients[ci];
    int ri = room_find(c->room_id);
    line_t l;

    c->room_id = 0;                     /* ra khỏi phòng trước: người rời không nhận EVT_USER_LEFT */
    event_forget(ci);
    if (ri < 0)
        return;
    event_begin(&l, ri, "EVT_USER_LEFT");
    line_str(&l, c->username);
    line_int(&l, room_member_count(rooms[ri].id));
    event_commit(ri, &l, 0, 0);
}

void room_cmd_create(int ci, char **f, int nf)
{
    client_t *c = &clients[ci];
    size_t n = strlen(f[1]);
    room_t *r;
    line_t l;

    (void)nf;
    if (n < 1 || n > MAX_NAME) {
        reply_err(ci, "E_INVALID", "Room name must be 1-100 bytes");
        return;
    }
    if (c->room_id) {
        reply_err(ci, "E_IN_ROOM", "Leave your current room first");
        return;
    }
    if (n_rooms >= MAX_ROOMS) {
        reply_err(ci, "E_INTERNAL", "Server is full");
        return;
    }
    r = &rooms[n_rooms++];
    memset(r, 0, sizeof *r);
    r->id = next_room_id++;
    snprintf(r->name, sizeof r->name, "%s", f[1]);
    snprintf(r->owner, sizeof r->owner, "%s", c->username);
    r->status = ROOM_WAITING;
    r->created_at = time(NULL);
    storage_save_rooms();
    storage_save_meta();

    c->room_id = r->id;                 /* P9: người tạo tự vào phòng, last_seq = 0 */
    event_member_reset(ci, 0);
    line_begin(&l, "OK_ROOM_CREATED");
    line_int(&l, r->id);
    reply(ci, &l);
}

void room_cmd_list(int ci, char **f, int nf)
{
    line_t l;
    int i;

    (void)f;
    (void)nf;
    /* Response nhiều dòng ghi liền một khối, không event nào chen giữa (P6) */
    line_begin(&l, "OK_ROOMS");
    line_int(&l, n_rooms);
    reply(ci, &l);
    for (i = 0; i < n_rooms; i++) {
        line_begin(&l, "ROOM");
        line_int(&l, rooms[i].id);
        line_str(&l, rooms[i].name);
        line_str(&l, rooms[i].owner);
        line_str(&l, room_status_name(rooms[i].status));
        line_int(&l, room_member_count(rooms[i].id));
        line_int(&l, room_item_count(rooms[i].id));
        net_send(ci, &l);
    }
    line_begin(&l, "END_ROOMS");
    net_send(ci, &l);
}

void room_cmd_join(int ci, char **f, int nf)
{
    client_t *c = &clients[ci];
    int id, last, ri, replay;
    room_t *r;
    line_t l;

    (void)nf;
    if (proto_parse_int(f[1], 0, 2147483647, &id) < 0
        || proto_parse_int(f[2], 0, 2147483647, &last) < 0) {
        reply_err(ci, "E_INVALID", "room_id and last_seq must be non-negative integers");
        return;
    }
    ri = room_find(id);
    if (ri < 0) {
        reply_err(ci, "E_NOT_FOUND", "Room not found");
        return;
    }
    if (c->room_id) {
        reply_err(ci, "E_IN_ROOM", "Leave your current room first");
        return;
    }
    r = &rooms[ri];
    if (r->status == ROOM_FINISHED) {
        reply_err(ci, "E_ROOM_STATE", "Room has finished");
        return;
    }

    /* v1.1 (PROTOCOL.md mục 5): gửi bù nếu còn đủ event trong ring, không thì ảnh chụp */
    replay = last > 0 && last <= r->ev_seq && (last == r->ev_seq || event_in_ring(ri, last + 1));
    c->room_id = id;
    event_member_reset(ci, replay ? last : r->ev_seq);

    line_begin(&l, "OK_JOINED");
    line_int(&l, r->id);
    line_str(&l, r->name);
    line_str(&l, r->owner);
    line_str(&l, room_status_name(r->status));
    line_int(&l, room_member_count(r->id));
    line_int(&l, r->ev_seq);
    line_int(&l, replay);
    reply(ci, &l);

    if (replay)
        event_send_range(ci, ri, last + 1, r->ev_seq);
    else if (r->status == ROOM_RUNNING && r->active_item)
        auction_send_snapshot(ci, ri);

    /* Gửi cho cả phòng, kể cả người vừa vào, để dãy số không bị hở */
    event_begin(&l, ri, "EVT_USER_JOINED");
    line_str(&l, c->username);
    line_int(&l, room_member_count(r->id));
    event_commit(ri, &l, 0, 0);
}

void room_cmd_leave(int ci, char **f, int nf)
{
    line_t l;

    (void)f;
    (void)nf;
    if (!clients[ci].room_id) {
        reply_err(ci, "E_NOT_IN_ROOM", "You are not in a room");
        return;
    }
    line_begin(&l, "OK_LEFT");
    reply(ci, &l);
    room_leave(ci);
}
