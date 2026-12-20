#include "dispatch.h"

#include <stdio.h>
#include <string.h>

#include "auction.h"
#include "auth.h"
#include "autobid.h"
#include "chat.h"
#include "clock.h"
#include "event.h"
#include "item.h"
#include "lobby.h"
#include "log.h"
#include "net.h"
#include "room.h"
#include "search.h"

typedef void (*handler_t)(int ci, char **f, int nf);

static void cmd_ping(int ci, char **f, int nf)
{
    line_t l;

    (void)f;
    (void)nf;
    line_begin(&l, "OK_PONG");
    reply(ci, &l);
}

/* Mỗi người thêm dòng cho lệnh của mình (PHAN_CONG.md). nfields tính cả tên lệnh. */
static const struct {
    const char *name;
    int         nfields;
    int         need_auth;
    handler_t   fn;
} TABLE[] = {
    { "REGISTER",      3, 0, auth_register },
    { "LOGIN",         3, 0, auth_login },
    { "LOGOUT",        1, 1, auth_logout },
    { "PING",          1, 0, cmd_ping },
    { "LIST_ROOMS",    1, 1, lobby_cmd_list_rooms },
    { "CREATE_ROOM",   2, 1, lobby_cmd_create_room },
    { "JOIN_ROOM",     3, 1, room_cmd_join },
    { "LEAVE_ROOM",    1, 1, room_cmd_leave },
    { "ADD_ITEM",      7, 1, item_cmd_add },
    { "DEL_ITEM",      3, 1, item_cmd_del },
    { "LIST_ITEMS",    2, 1, item_cmd_list },
    { "START_AUCTION", 2, 1, auction_cmd_start },
    { "BID",           3, 1, auction_cmd_bid },
    { "BUY_NOW",       2, 1, auction_cmd_buy_now },
    /* v1.2 */
    { "TIME_LEFT",       1, 1, auction_cmd_time_left },
    { "CLOSE_ROOM",      2, 1, auction_cmd_close_room },
    { "CHAT",            2, 1, chat_cmd_send },
    { "AUTO_BID",        3, 1, autobid_cmd_set },
    { "AUTO_BID_CANCEL", 2, 1, autobid_cmd_cancel },
    { "AUTO_BID_STATUS", 2, 1, autobid_cmd_status },
    { "SEARCH_ITEMS",  2, 1, search_cmd_items },
    { "HISTORY",       1, 1, search_cmd_history },
    { "ROOM_RESULT",   2, 1, search_cmd_room_result },
};

void reply(int ci, const line_t *l)
{
    snprintf(clients[ci].result, sizeof clients[ci].result, "OK");
    net_send(ci, l);
}

void reply_err(int ci, const char *code, const char *msg)
{
    line_t l;

    line_begin(&l, "ERR");
    line_str(&l, code);
    line_str(&l, msg);
    snprintf(clients[ci].result, sizeof clients[ci].result, "%s", code);
    net_send(ci, &l);
}

/* Tham số của lệnh để ghi log. Không bao giờ ghi mật khẩu (DATA_MODEL.md mục 7). */
static void summary(char *out, size_t cap, char **f, int nf)
{
    size_t len = 0;
    int last = nf, i;

    out[0] = '\0';
    if (strcmp(f[0], "CHAT") == 0) {    /* không ghi nội dung chat vào log (DATA_MODEL.md mục 8) */
        snprintf(out, cap, " len=%zu", nf > 1 ? strlen(f[1]) : (size_t)0);
        return;
    }
    if (strcmp(f[0], "REGISTER") == 0 || strcmp(f[0], "LOGIN") == 0)
        last = nf > 2 ? 2 : nf;
    for (i = 1; i < last && len < cap; i++)
        len += (size_t)snprintf(out + len, cap - len, " %.40s", f[i]);
    for (i = 0; out[i]; i++)
        if ((unsigned char)out[i] < ' ')
            out[i] = ' ';               /* mô tả có thể chứa xuống dòng */
}

void dispatch_line(int ci, char *line)
{
    client_t *c = &clients[ci];
    char *f[MAX_FIELDS], user[MAX_USERNAME + 1], args[200] = "";
    int nf, k, i, bad;
    int ntable = (int)(sizeof TABLE / sizeof TABLE[0]);

    if (line[0] == '\0')
        return;                         /* P15: dòng rỗng thì bỏ qua */

    nf = proto_split(line, f, MAX_FIELDS);
    if (strcmp(f[0], "ACK") == 0) {     /* v1.1: không phải request, không trả lời */
        event_on_ack(ci, f, nf);
        return;
    }

    snprintf(user, sizeof user, "%s", c->username[0] ? c->username : "-");
    c->result[0] = '\0';

    /*
     * v1.2.1: xô token chống dồn request. Mỗi request tốn 1 token, xô hồi REQ_PER_SEC token mỗi
     * giây, chứa tối đa REQ_BURST. Hết token thì E_RATE_LIMIT (request bị bỏ); nợ quá REQ_BURST
     * thì đóng kết nối. ACK không tính (ở trên), PING không tính để giữ kết nối sống.
     */
    if (strcmp(f[0], "PING") != 0) {
        msec_t now = clock_ms();

        c->req_tokens += (double)(now - c->req_refill_at) * REQ_PER_SEC / 1000.0;
        if (c->req_tokens > REQ_BURST)
            c->req_tokens = REQ_BURST;
        c->req_refill_at = now;
        if (c->req_tokens < 1) {
            c->req_tokens -= 1;
            reply_err(ci, "E_RATE_LIMIT", "Too many requests, slow down");
            if (c->req_tokens < -REQ_BURST) {
                log_warn("%s request flood, closing", net_src(ci));
                net_close_after_flush(ci);
            }
            return;
        }
        c->req_tokens -= 1;
    }
    for (k = 0; k < ntable && strcmp(f[0], TABLE[k].name) != 0; k++)
        ;

    if (k == ntable) {
        reply_err(ci, "E_UNKNOWN_CMD", "Unknown command");
        log_info("fd=%d %s:%d user=%s %.32s -> %s", c->fd, c->ip, c->port, user, f[0], c->result);
        return;
    }

    bad = nf < 0;
    for (i = 0; !bad && i < nf; i++)
        if (proto_unescape(f[i]) < 0)
            bad = 1;

    if (bad || nf != TABLE[k].nfields)
        reply_err(ci, "E_SYNTAX", "Wrong number of fields or bad escape");
    else if (TABLE[k].need_auth && !c->username[0])
        reply_err(ci, "E_AUTH", "Please log in");
    else
        TABLE[k].fn(ci, f, nf);

    if (!bad && nf > 0)
        summary(args, sizeof args, f, nf);
    log_info("fd=%d %s:%d user=%s %s%s -> %s", c->fd, c->ip, c->port, user, TABLE[k].name, args,
             c->result[0] ? c->result : "?");
}
