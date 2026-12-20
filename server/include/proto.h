#ifndef PROTO_H
#define PROTO_H

/*
 * Tách field, escape và ghép dòng theo PROTOCOL.md mục 1.
 * Dùng chung cho dòng protocol và dòng trong các file của data/.
 */

#include <stddef.h>

#include "model.h"

/* Một dòng đang ghép. Không bao giờ dài quá MAX_LINE - 1 byte (chừa chỗ cho '\n'). */
typedef struct {
    char   buf[MAX_LINE];
    size_t len;
    int    nfields;
    int    overflow;                /* 1 nếu đã phải cắt bớt */
} line_t;

/* Tách tại chỗ theo '|'. Trả số field, hoặc -1 nếu nhiều hơn max_fields. */
int  proto_split(char *line, char **fields, int max_fields);

/* Bỏ escape tại chỗ (\\ \p \n). Trả -1 nếu gặp escape lạ. */
int  proto_unescape(char *s);

/* Số nguyên hệ 10, chỉ gồm chữ số, nằm trong [min, max]. Trả -1 nếu sai. */
int  proto_parse_ll(const char *s, long long min, long long max, long long *out);
int  proto_parse_int(const char *s, int min, int max, int *out);

void line_begin(line_t *l, const char *type);  /* field đầu là tên message, không escape */
void line_clear(line_t *l);                    /* dòng rỗng, field sau là field đầu */
void line_str(line_t *l, const char *s);       /* thêm một field chuỗi, có escape */
void line_int(line_t *l, long long v);         /* thêm một field số */

#endif
