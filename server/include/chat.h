#ifndef CHAT_H
#define CHAT_H

/* CHAT và lịch sử chat khi vào phòng (PROTOCOL.md mục 10, v1.2) */

void chat_cmd_send(int ci, char **f, int nf);

/* EVT_CHAT|0|... gửi riêng người vừa vào phòng (ảnh chụp, không ACK), tin cũ trước */
void chat_send_history(int ci, int ri);

#endif
