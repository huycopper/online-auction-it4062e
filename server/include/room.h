#ifndef ROOM_H
#define ROOM_H

/* CREATE_ROOM, LIST_ROOMS, JOIN_ROOM, LEAVE_ROOM (PROTOCOL.md mục 5) */

int  room_find(int room_id);              /* chỉ số trong rooms[], -1 nếu không có */
int  room_member_count(int room_id);
int  room_item_count(int room_id);

/* Cho client rời phòng đang ở, gửi EVT_USER_LEFT cho những người còn lại */
void room_leave(int ci);

void room_cmd_create(int ci, char **f, int nf);
void room_cmd_list(int ci, char **f, int nf);
void room_cmd_join(int ci, char **f, int nf);
void room_cmd_leave(int ci, char **f, int nf);

#endif
