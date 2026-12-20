#include "proto.h"

#include <stdio.h>
#include <string.h>

int proto_split(char *line, char **fields, int max_fields)
{
    int n = 0;
    char *p = line;

    for (;;) {
        char *bar;

        if (n == max_fields)
            return -1;
        fields[n++] = p;
        bar = strchr(p, '|');
        if (!bar)
            return n;
        *bar = '\0';
        p = bar + 1;
    }
}

int proto_unescape(char *s)
{
    char *w = s;
    const char *r;

    for (r = s; *r; r++) {
        if (*r != '\\') {
            *w++ = *r;
            continue;
        }
        r++;
        if (*r == '\\')
            *w++ = '\\';
        else if (*r == 'p')
            *w++ = '|';
        else if (*r == 'n')
            *w++ = '\n';
        else
            return -1;                  /* escape lạ, hoặc '\' ở cuối field */
    }
    *w = '\0';
    return 0;
}

int proto_parse_ll(const char *s, long long min, long long max, long long *out)
{
    size_t i, n = strlen(s);
    long long v = 0;

    if (n == 0 || n > 18)               /* 18 chữ số chưa thể tràn long long */
        return -1;
    for (i = 0; i < n; i++) {
        if (s[i] < '0' || s[i] > '9')
            return -1;
        v = v * 10 + (s[i] - '0');
    }
    if (v < min || v > max)
        return -1;
    *out = v;
    return 0;
}

int proto_parse_int(const char *s, int min, int max, int *out)
{
    long long v;

    if (proto_parse_ll(s, min, max, &v) < 0)
        return -1;
    *out = (int)v;
    return 0;
}

static void put(line_t *l, const char *s, size_t n)
{
    if (l->overflow || l->len + n > MAX_LINE - 1) {
        l->overflow = 1;
        return;
    }
    memcpy(l->buf + l->len, s, n);
    l->len += n;
    l->buf[l->len] = '\0';
}

void line_clear(line_t *l)
{
    l->len = 0;
    l->nfields = 0;
    l->overflow = 0;
    l->buf[0] = '\0';
}

void line_begin(line_t *l, const char *type)
{
    line_clear(l);
    put(l, type, strlen(type));
    l->nfields = 1;
}

void line_str(line_t *l, const char *s)
{
    if (l->nfields++ > 0)
        put(l, "|", 1);
    for (; *s; s++) {
        if (*s == '\\')
            put(l, "\\\\", 2);
        else if (*s == '|')
            put(l, "\\p", 2);
        else if (*s == '\n')
            put(l, "\\n", 2);
        else
            put(l, s, 1);
    }
}

void line_int(line_t *l, long long v)
{
    char tmp[32];
    int n = snprintf(tmp, sizeof tmp, "%lld", v);

    if (l->nfields++ > 0)
        put(l, "|", 1);
    put(l, tmp, (size_t)n);
}
