#ifndef ROOM_H
#define ROOM_H

/* JOIN_ROOM, LEAVE_ROOM và các hàm tra cứu phòng (PROTOCOL.md mục 5).
   CREATE_ROOM, LIST_ROOMS ở lobby.c. */

int  room_find(int room_id);              /* chỉ số trong rooms[], -1 nếu không có */
int  room_member_count(int room_id);
int  room_item_count(int room_id);

/* Cho client rời phòng đang ở, gửi EVT_USER_LEFT cho những người còn lại */
void room_leave(int ci);

void room_cmd_join(int ci, char **f, int nf);
void room_cmd_leave(int ci, char **f, int nf);

#endif
