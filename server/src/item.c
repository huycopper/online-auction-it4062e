#include "item.h"

#include <stdio.h>
#include <string.h>

#include "dispatch.h"
#include "net.h"
#include "room.h"
#include "storage.h"

int item_find(int item_id)
{
    int i;

    for (i = 0; i < n_items; i++)
        if (items[i].id == item_id)
            return i;
    return -1;
}

void item_cmd_add(int ci, char **f, int nf)
{
    int room_id, duration, ri;
    money_t start, buynow;
    size_t name_len = strlen(f[2]), desc_len = strlen(f[3]);
    item_t *it;
    line_t l;

    (void)nf;
    /* E_INVALID kiểm tra trước các lỗi riêng (PROTOCOL.md mục 2) */
    if (proto_parse_int(f[1], 0, 2147483647, &room_id) < 0) {
        reply_err(ci, "E_INVALID", "room_id must be a number");
        return;
    }
    if (name_len < 1 || name_len > MAX_NAME || desc_len > MAX_DESC) {
        reply_err(ci, "E_INVALID", "Name must be 1-100 bytes, description at most 1000 bytes");
        return;
    }
    if (proto_parse_ll(f[4], 1, MAX_PRICE, &start) < 0) {
        reply_err(ci, "E_INVALID", "start_price must be 1..10^12");
        return;
    }
    if (proto_parse_ll(f[5], 0, MAX_PRICE, &buynow) < 0
        || (buynow != 0 && buynow < start + MIN_INCREMENT)) {
        reply_err(ci, "E_INVALID", "buynow_price must be 0 or at least start_price + 10000");
        return;
    }
    if (proto_parse_int(f[6], MIN_DURATION, MAX_DURATION, &duration) < 0) {
        reply_err(ci, "E_INVALID", "duration_sec must be 60..3600");
        return;
    }
    ri = room_find(room_id);
    if (ri < 0) {
        reply_err(ci, "E_NOT_FOUND", "Room not found");
        return;
    }
    if (strcmp(rooms[ri].owner, clients[ci].username) != 0) {
        reply_err(ci, "E_PERMISSION", "Only the room owner can add items");
        return;
    }
    if (rooms[ri].status != ROOM_WAITING) {
        reply_err(ci, "E_ROOM_STATE", "Room has already started");
        return;
    }
    if (n_items >= MAX_ITEMS) {
        reply_err(ci, "E_INTERNAL", "Server is full");
        return;
    }

    it = &items[n_items++];
    memset(it, 0, sizeof *it);
    it->id = next_item_id++;            /* bộ đếm chỉ tăng, không dùng lại id đã xóa */
    it->room_id = room_id;
    snprintf(it->name, sizeof it->name, "%s", f[2]);
    snprintf(it->desc, sizeof it->desc, "%s", f[3]);
    it->start_price = start;
    it->buynow_price = buynow;
    it->duration_sec = duration;
    it->status = ITEM_PENDING;
    it->price = start;
    it->reason = REASON_NONE;
    storage_save_items();
    storage_save_meta();

    line_begin(&l, "OK_ITEM_ADDED");
    line_int(&l, it->id);
    reply(ci, &l);
}

void item_cmd_del(int ci, char **f, int nf)
{
    int room_id, item_id, ri, ii;
    line_t l;

    (void)nf;
    if (proto_parse_int(f[1], 0, 2147483647, &room_id) < 0
        || proto_parse_int(f[2], 0, 2147483647, &item_id) < 0) {
        reply_err(ci, "E_INVALID", "room_id and item_id must be numbers");
        return;
    }
    ri = room_find(room_id);
    ii = item_find(item_id);
    if (ri < 0 || ii < 0 || items[ii].room_id != room_id) {
        reply_err(ci, "E_NOT_FOUND", "Room or item not found");
        return;
    }
    if (strcmp(rooms[ri].owner, clients[ci].username) != 0) {
        reply_err(ci, "E_PERMISSION", "Only the room owner can delete items");
        return;
    }
    if (rooms[ri].status != ROOM_WAITING) {
        reply_err(ci, "E_ROOM_STATE", "Room has already started");
        return;
    }
    /* Dồn mảng, giữ thứ tự item_id tăng dần (thứ tự hàng đợi) */
    memmove(&items[ii], &items[ii + 1], (size_t)(n_items - ii - 1) * sizeof items[0]);
    n_items--;
    storage_save_items();

    line_begin(&l, "OK_ITEM_DELETED");
    reply(ci, &l);
}

void item_cmd_list(int ci, char **f, int nf)
{
    int room_id, i;
    line_t l;

    (void)nf;
    if (proto_parse_int(f[1], 0, 2147483647, &room_id) < 0) {
        reply_err(ci, "E_INVALID", "room_id must be a number");
        return;
    }
    if (room_find(room_id) < 0) {
        reply_err(ci, "E_NOT_FOUND", "Room not found");
        return;
    }
    line_begin(&l, "OK_ITEMS");
    line_int(&l, room_item_count(room_id));
    reply(ci, &l);
    for (i = 0; i < n_items; i++) {
        const item_t *it = &items[i];

        if (it->room_id != room_id)
            continue;
        line_begin(&l, "ITEM");
        line_int(&l, it->id);
        line_str(&l, it->name);
        line_str(&l, it->desc);
        line_str(&l, item_status_name(it->status));
        line_int(&l, it->start_price);
        line_int(&l, it->buynow_price);
        line_int(&l, it->duration_sec);
        line_int(&l, it->price);
        line_str(&l, it->leader[0] ? it->leader : "-");
        net_send(ci, &l);
    }
    line_begin(&l, "END_ITEMS");
    net_send(ci, &l);
}
