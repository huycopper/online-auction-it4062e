#include "lobby.h"

#include <stdio.h>
#include <string.h>

#include "autobid.h"
#include "dispatch.h"
#include "event.h"
#include "net.h"
#include "room.h"
#include "storage.h"

void lobby_cmd_create_room(int ci, char **f, int nf)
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
    {
        int open_rooms = 0, i;

        for (i = 0; i < n_rooms; i++)
            if (rooms[i].status != ROOM_FINISHED && strcmp(rooms[i].owner, c->username) == 0)
                open_rooms++;
        if (open_rooms >= MAX_OPEN_ROOMS) {     /* v1.2.1: một người không chiếm hết phòng */
            char msg[64];

            snprintf(msg, sizeof msg, "You already have %d open rooms", MAX_OPEN_ROOMS);
            reply_err(ci, "E_LIMIT", msg);
            return;
        }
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

    autobid_clear_user_other_rooms(c->username, r->id);    /* v1.2.1: sang phòng khác */
    c->room_id = r->id;                 /* P9: người tạo tự vào phòng, last_seq = 0 */
    event_member_reset(ci, 0);
    line_begin(&l, "OK_ROOM_CREATED");
    line_int(&l, r->id);
    reply(ci, &l);
}

void lobby_cmd_list_rooms(int ci, char **f, int nf)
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
