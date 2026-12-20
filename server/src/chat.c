#include "chat.h"

#include <ctype.h>
#include <stdio.h>
#include <string.h>

#include "dispatch.h"
#include "event.h"
#include "log.h"
#include "net.h"
#include "room.h"

/* 1..MAX_CHAT byte, không chỉ gồm khoảng trắng, không có ký tự điều khiển (trừ xuống dòng) */
static int valid_text(const char *s)
{
    size_t n = strlen(s);
    int has_visible = 0;

    if (n < 1 || n > MAX_CHAT)
        return 0;
    for (; *s; s++) {
        unsigned char ch = (unsigned char)*s;

        if (ch < 0x20 && ch != '\n')
            return 0;
        if (!isspace(ch))
            has_visible = 1;
    }
    return has_visible;
}

/* Tối đa CHAT_BURST tin trong CHAT_WINDOW giây. Ô chat_ts[chat_idx] là tin cũ nhất trong vòng. */
static int rate_limited(client_t *c, msec_t now)
{
    if (c->chat_ts[c->chat_idx] != 0 && now - c->chat_ts[c->chat_idx] < (msec_t)CHAT_WINDOW * 1000)
        return 1;
    c->chat_ts[c->chat_idx] = now;
    c->chat_idx = (c->chat_idx + 1) % CHAT_BURST;
    return 0;
}

void chat_cmd_send(int ci, char **f, int nf)
{
    client_t *c = &clients[ci];
    time_t now = time(NULL);
    chat_msg_t *m;
    room_t *r;
    int ri;
    line_t l;

    (void)nf;
    if (!valid_text(f[1])) {
        reply_err(ci, "E_INVALID", "Chat text must be 1-500 bytes");
        return;
    }
    if (!c->room_id || (ri = room_find(c->room_id)) < 0) {
        reply_err(ci, "E_NOT_IN_ROOM", "You are not in a room");
        return;
    }
    if (rate_limited(c, clock_ms())) {
        reply_err(ci, "E_RATE_LIMIT", "Too many messages, slow down");
        return;
    }

    r = &rooms[ri];
    m = &r->chat[r->chat_count % CHAT_HISTORY];
    snprintf(m->user, sizeof m->user, "%s", c->username);
    snprintf(m->text, sizeof m->text, "%s", f[1]);
    m->ts = now;
    r->chat_count++;

    line_begin(&l, "OK_CHAT");          /* response đi trước event (P6) */
    reply(ci, &l);

    event_begin(&l, ri, "EVT_CHAT");
    line_str(&l, m->user);
    line_int(&l, (long long)m->ts);
    line_str(&l, m->text);
    event_commit(ri, &l, 0, 0);
}

void chat_send_history(int ci, int ri)
{
    const room_t *r = &rooms[ri];
    int first = r->chat_count > CHAT_HISTORY ? r->chat_count - CHAT_HISTORY : 0;
    int k;

    for (k = first; k < r->chat_count; k++) {
        const chat_msg_t *m = &r->chat[k % CHAT_HISTORY];
        line_t l;

        line_begin(&l, "EVT_CHAT");
        line_int(&l, 0);                /* ev_seq = 0: ảnh chụp, không thuộc dãy số */
        line_int(&l, r->id);
        line_str(&l, m->user);
        line_int(&l, (long long)m->ts);
        line_str(&l, m->text);
        net_send(ci, &l);
    }
}
