#include "event.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "auction.h"
#include "log.h"
#include "net.h"
#include "room.h"

static int relaxed;

void event_set_relaxed(int on)
{
    relaxed = on;
}

void event_begin(line_t *l, int ri, const char *type)
{
    line_begin(l, type);
    line_int(l, rooms[ri].ev_seq + 1);
    line_int(l, rooms[ri].id);
}

/* <seconds_left> luôn tính theo đồng hồ lúc gửi, kể cả khi gửi lại hay gửi bù */
static void send_one(int ci, const event_t *e, msec_t now)
{
    char buf[MAX_LINE + 32];
    int n;

    if (e->has_secs)
        n = snprintf(buf, sizeof buf, "%s|%d\n", e->line, auction_seconds_left(e->item_id, now));
    else
        n = snprintf(buf, sizeof buf, "%s\n", e->line);
    if (n > 0)
        net_send_text(ci, buf, (size_t)n < sizeof buf ? (size_t)n : sizeof buf - 1);
}

void event_commit(int ri, const line_t *l, int item_id, int has_secs)
{
    room_t *r = &rooms[ri];
    event_t *e;
    msec_t now = clock_ms();
    int i;

    if (l->overflow)
        log_warn("room=%d event too long, truncated", r->id);
    r->ev_seq++;
    e = &r->ring[r->ev_seq % EVENT_RING];
    free(e->line);                      /* event cũ nhất bị đẩy ra khỏi ring */
    e->line = strdup(l->buf);
    e->seq = e->line ? r->ev_seq : 0;
    e->item_id = item_id;
    e->has_secs = has_secs;
    if (!e->line) {
        log_error("room=%d out of memory for event %d", r->id, r->ev_seq);
        return;
    }

    /* Gửi cho mọi thành viên của phòng lúc này, kể cả người gây ra event */
    for (i = 0; i < MAX_CLIENTS; i++) {
        client_t *c = &clients[i];

        if (c->fd < 0 || c->kill || c->closing || c->room_id != r->id)
            continue;
        if (!relaxed && c->retry_at == 0) {
            c->retry_at = now + (msec_t)ACK_TIMEOUT * 1000;
            c->retries = 0;
        }
        send_one(i, e, now);
    }
}

int event_in_ring(int ri, int seq)
{
    const room_t *r = &rooms[ri];
    const event_t *e;

    if (seq < 1 || seq > r->ev_seq)
        return 0;
    e = &r->ring[seq % EVENT_RING];
    return e->seq == seq && e->line != NULL;
}

void event_send_range(int ci, int ri, int from, int to)
{
    msec_t now = clock_ms();
    int s;

    for (s = from; s <= to; s++)
        if (event_in_ring(ri, s))
            send_one(ci, &rooms[ri].ring[s % EVENT_RING], now);
}

void event_member_reset(int ci, int acked)
{
    client_t *c = &clients[ci];
    int ri = room_find(c->room_id);

    c->acked_seq = acked;
    c->retries = 0;
    c->retry_at = (!relaxed && ri >= 0 && acked < rooms[ri].ev_seq)
                  ? clock_ms() + (msec_t)ACK_TIMEOUT * 1000 : 0;
}

void event_forget(int ci)
{
    clients[ci].acked_seq = 0;
    clients[ci].retries = 0;
    clients[ci].retry_at = 0;
}

void event_on_ack(int ci, char **f, int nf)
{
    client_t *c = &clients[ci];
    int room_id, seq, ri;

    if (nf != 3 || proto_parse_int(f[1], 1, 2147483647, &room_id) < 0
        || proto_parse_int(f[2], 0, 2147483647, &seq) < 0) {
        log_warn("%s bad ACK ignored", net_src(ci));
        return;
    }
    ri = room_find(room_id);
    if (!c->username[0] || c->room_id != room_id || ri < 0) {
        log_warn("%s ACK for room %d ignored: not in that room", net_src(ci), room_id);
        return;
    }
    if (seq > rooms[ri].ev_seq) {
        log_warn("%s ACK %d ignored: room %d only has %d events", net_src(ci), seq, room_id,
                 rooms[ri].ev_seq);
        return;
    }
    if (seq <= c->acked_seq)
        return;                         /* ACK lặp lại sau khi server gửi lại: bình thường */
    c->acked_seq = seq;
    if (relaxed || seq == rooms[ri].ev_seq)
        c->retry_at = 0;
    else if (c->retries > 0)
        c->retry_at = clock_ms();       /* đang gửi lại theo lô: client theo kịp, gửi lô kế ngay */
    else
        c->retry_at = clock_ms() + (msec_t)ACK_TIMEOUT * 1000;
    c->retries = 0;
}

void event_tick(msec_t now)
{
    int i;

    if (relaxed)
        return;
    for (i = 0; i < MAX_CLIENTS; i++) {
        client_t *c = &clients[i];
        room_t *r;
        int ri, last;

        if (c->fd < 0 || c->kill || c->closing || !c->retry_at || now < c->retry_at)
            continue;
        ri = room_find(c->room_id);
        if (ri < 0) {
            c->retry_at = 0;
            continue;
        }
        r = &rooms[ri];
        if (c->acked_seq >= r->ev_seq) {
            c->retry_at = 0;
            continue;
        }
        if (c->retries >= MAX_RETRIES) {
            log_warn("%s no ACK for event %d after %d resends, closing", net_src(i),
                     c->acked_seq + 1, MAX_RETRIES);
            net_kill(i, "no ACK");
            continue;
        }
        if (!event_in_ring(ri, c->acked_seq + 1)) {
            log_warn("%s missed event %d is no longer in the ring, closing", net_src(i),
                     c->acked_seq + 1);
            net_kill(i, "too far behind");
            continue;
        }
        c->retries++;
        /* v1.2.1: chỉ gửi lại một lô, không dội cả phần tồn lên đường truyền đang yếu.
         * Client ACK lô này thì lô sau được gửi lại ở lượt kế tiếp (sau ACK_TIMEOUT). */
        last = r->ev_seq < c->acked_seq + RESEND_BATCH ? r->ev_seq : c->acked_seq + RESEND_BATCH;
        log_info("%s resend events %d..%d of %d (try %d/%d)", net_src(i), c->acked_seq + 1, last,
                 r->ev_seq, c->retries, MAX_RETRIES);
        event_send_range(i, ri, c->acked_seq + 1, last);
        c->retry_at = now + (msec_t)ACK_TIMEOUT * 1000;
    }
}

msec_t event_next_retry(void)
{
    msec_t best = 0;
    int i;

    if (relaxed)
        return 0;
    for (i = 0; i < MAX_CLIENTS; i++) {
        const client_t *c = &clients[i];

        if (c->fd >= 0 && !c->closing && c->retry_at && (!best || c->retry_at < best))
            best = c->retry_at;
    }
    return best;
}

void event_free_all(void)
{
    int ri, k;

    for (ri = 0; ri < n_rooms; ri++)
        for (k = 0; k < EVENT_RING; k++) {
            free(rooms[ri].ring[k].line);
            rooms[ri].ring[k].line = NULL;
        }
}
