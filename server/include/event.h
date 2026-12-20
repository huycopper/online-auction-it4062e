#ifndef EVENT_H
#define EVENT_H

/*
 * Event của phòng (v1.1, PROTOCOL.md mục 8): đánh số ev_seq, giữ trong ring buffer,
 * gửi cho mọi thành viên, nhận ACK, gửi lại khi quá ACK_TIMEOUT.
 *
 * Cách tạo một event:
 *     line_t l;
 *     event_begin(&l, ri, "EVT_NEW_BID");   // EVT_NEW_BID|<ev_seq>|<room_id>
 *     line_int(&l, item_id); ...            // các field còn lại, trừ <seconds_left>
 *     event_commit(ri, &l, item_id, 1);     // 1: thêm <seconds_left> lúc gửi
 */

#include <time.h>

#include "clock.h"
#include "proto.h"

void event_set_relaxed(int on);           /* --nc: không gửi lại, không đóng vì thiếu ACK */

void event_begin(line_t *l, int ri, const char *type);
void event_commit(int ri, const line_t *l, int item_id, int has_secs);

int  event_in_ring(int ri, int seq);
void event_send_range(int ci, int ri, int from, int to);

void event_member_reset(int ci, int acked);   /* client vừa vào phòng */
void event_forget(int ci);                    /* client vừa rời phòng */
void event_on_ack(int ci, char **f, int nf);  /* ACK|<room_id>|<ev_seq>, không trả lời */

void   event_tick(msec_t now);                /* gửi lại, hoặc đóng client không ACK */
msec_t event_next_retry(void);                /* mốc clock_ms(), 0 nếu không chờ ai */
void   event_free_all(void);

#endif
