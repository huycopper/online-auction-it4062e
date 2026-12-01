#ifndef DISPATCH_H
#define DISPATCH_H

/*
 * Bảng lệnh và các lỗi chung (PROTOCOL.md mục 2):
 * E_UNKNOWN_CMD → E_SYNTAX → E_AUTH → hàm xử lý của từng lệnh.
 */

#include "proto.h"

void dispatch_line(int ci, char *line);

/* Mọi hàm xử lý trả lời đúng một lần, qua một trong hai hàm này */
void reply(int ci, const line_t *l);
void reply_err(int ci, const char *code, const char *msg);

#endif
