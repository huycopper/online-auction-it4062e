#ifndef LOBBY_H
#define LOBBY_H

/* Lệnh ở sảnh, khi chưa vào phòng nào: CREATE_ROOM, LIST_ROOMS (PROTOCOL.md mục 5) */

void lobby_cmd_create_room(int ci, char **f, int nf);
void lobby_cmd_list_rooms(int ci, char **f, int nf);

#endif
