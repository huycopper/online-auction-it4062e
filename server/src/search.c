#include "search.h"

#include <ctype.h>
#include <stdio.h>
#include <string.h>

#include "dispatch.h"
#include "net.h"
#include "room.h"
#include "storage.h"

/* Tìm chuỗi con, không phân biệt hoa thường với chữ cái ASCII */
static int icontains(const char *hay, const char *needle)
{
    size_t n = strlen(needle);

    for (; *hay; hay++) {
        size_t i = 0;

        while (i < n && hay[i] && tolower((unsigned char)hay[i]) == tolower((unsigned char)needle[i]))
            i++;
        if (i == n)
            return 1;
    }
    return 0;
}

/* Giá cuối của món đã kết thúc: SOLD là giá bán, UNSOLD là 0 */
static long long final_price(const item_t *it)
{
    return it->status == ITEM_SOLD ? it->price : 0;
}

void search_cmd_items(int ci, char **f, int nf)
{
    int found[MAX_SEARCH], cnt = 0, i;
    size_t n = strlen(f[1]);
    line_t l;

    (void)nf;
    if (n < 1 || n > MAX_KEYWORD) {
        reply_err(ci, "E_INVALID", "Keyword must be 1-100 bytes");
        return;
    }
    for (i = 0; i < n_items && cnt < MAX_SEARCH; i++)
        if (icontains(items[i].name, f[1]) || icontains(items[i].desc, f[1]))
            found[cnt++] = i;

    line_begin(&l, "OK_SEARCH");
    line_int(&l, cnt);
    reply(ci, &l);
    for (i = 0; i < cnt; i++) {
        const item_t *it = &items[found[i]];
        int ri = room_find(it->room_id);

        line_begin(&l, "FOUND");
        line_int(&l, it->room_id);
        line_str(&l, ri >= 0 ? rooms[ri].name : "-");
        line_str(&l, ri >= 0 ? room_status_name(rooms[ri].status) : "-");
        line_int(&l, it->id);
        line_str(&l, it->name);
        line_str(&l, item_status_name(it->status));
        line_int(&l, it->price);
        net_send(ci, &l);
    }
    line_begin(&l, "END_SEARCH");
    net_send(ci, &l);
}

void search_cmd_history(int ci, char **f, int nf)
{
    static int ids[MAX_ITEMS];
    int idx[MAX_ITEMS], cnt = 0, n, i, j;
    const char *me = clients[ci].username;
    line_t l;

    (void)f;
    (void)nf;
    /* Món đã kết thúc mà người dùng đã có ít nhất một lượt BID hoặc BUYNOW hợp lệ */
    n = storage_bid_items(me, ids, MAX_ITEMS);
    for (i = 0; i < n_items; i++) {
        if (items[i].status != ITEM_SOLD && items[i].status != ITEM_UNSOLD)
            continue;
        for (j = 0; j < n; j++)
            if (ids[j] == items[i].id) {
                idx[cnt++] = i;
                break;
            }
    }
    /* Mới nhất ở trên */
    for (i = 1; i < cnt; i++) {
        int v = idx[i];

        for (j = i; j > 0 && items[idx[j - 1]].ended_at < items[v].ended_at; j--)
            idx[j] = idx[j - 1];
        idx[j] = v;
    }

    line_begin(&l, "OK_HISTORY");
    line_int(&l, cnt);
    reply(ci, &l);
    for (i = 0; i < cnt; i++) {
        const item_t *it = &items[idx[i]];
        int ri = room_find(it->room_id);

        line_begin(&l, "HIST");
        line_int(&l, it->room_id);
        line_str(&l, ri >= 0 ? rooms[ri].name : "-");
        line_int(&l, it->id);
        line_str(&l, it->name);
        line_int(&l, final_price(it));
        line_int(&l, it->status == ITEM_SOLD && strcmp(it->leader, me) == 0);
        line_int(&l, (long long)it->ended_at);
        net_send(ci, &l);
    }
    line_begin(&l, "END_HISTORY");
    net_send(ci, &l);
}

void search_cmd_room_result(int ci, char **f, int nf)
{
    int room_id, cnt = 0, i;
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
    for (i = 0; i < n_items; i++)
        if (items[i].room_id == room_id
            && (items[i].status == ITEM_SOLD || items[i].status == ITEM_UNSOLD))
            cnt++;

    line_begin(&l, "OK_ROOM_RESULT");
    line_int(&l, cnt);
    reply(ci, &l);
    for (i = 0; i < n_items; i++) {
        const item_t *it = &items[i];

        if (it->room_id != room_id || (it->status != ITEM_SOLD && it->status != ITEM_UNSOLD))
            continue;
        line_begin(&l, "RESULT");
        line_int(&l, it->id);
        line_str(&l, it->name);
        line_str(&l, item_status_name(it->status));
        line_int(&l, final_price(it));
        line_str(&l, it->status == ITEM_SOLD ? it->leader : "-");
        line_str(&l, reason_name(it->reason));
        net_send(ci, &l);
    }
    line_begin(&l, "END_ROOM_RESULT");
    net_send(ci, &l);
}
