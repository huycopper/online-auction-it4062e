#include "log.h"

#include <stdarg.h>
#include <stdio.h>
#include <time.h>

static FILE *log_fp;

void log_open(const char *path)
{
    log_fp = fopen(path, "a");
    if (!log_fp)
        perror(path);
}

void log_close(void)
{
    if (log_fp)
        fclose(log_fp);
    log_fp = NULL;
}

void log_write(const char *level, const char *fmt, ...)
{
    char ts[32], msg[1024];
    time_t now = time(NULL);
    struct tm tm;
    va_list ap;

    localtime_r(&now, &tm);
    strftime(ts, sizeof ts, "%Y-%m-%d %H:%M:%S", &tm);
    va_start(ap, fmt);
    vsnprintf(msg, sizeof msg, fmt, ap);
    va_end(ap);

    fprintf(stderr, "%s [%s] %s\n", ts, level, msg);
    if (log_fp) {
        fprintf(log_fp, "%s [%s] %s\n", ts, level, msg);
        fflush(log_fp);                 /* server sập vẫn còn log */
    }
}
