#ifndef AUTOBID_H
#define AUTOBID_H

/* AUTO_BID, AUTO_BID_CANCEL, AUTO_BID_STATUS (PROTOCOL.md mục 10, v1.2) */

#include <time.h>

void autobid_cmd_set(int ci, char **f, int nf);
void autobid_cmd_cancel(int ci, char **f, int nf);
void autobid_cmd_status(int ci, char **f, int nf);

/* Gọi sau mỗi lượt giá hợp lệ (tay) và sau OK_AUTO_BID: auto-bid của người khác trả hộ */
void autobid_resolve(int ri, int ii, time_t now);

void autobid_clear_item(int item_id);                          /* món đã đóng */
void autobid_clear_user_room(const char *user, int room_id);   /* người dùng gửi LEAVE_ROOM */

#endif
