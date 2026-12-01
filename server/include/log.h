#ifndef LOG_H
#define LOG_H

/* Ghi server.log theo DATA_MODEL.md mục 8. Mỗi dòng in ra cả stderr. */

void log_open(const char *path);
void log_close(void);
void log_write(const char *level, const char *fmt, ...) __attribute__((format(printf, 2, 3)));

#define log_info(...)  log_write("INFO", __VA_ARGS__)
#define log_warn(...)  log_write("WARN", __VA_ARGS__)
#define log_error(...) log_write("ERROR", __VA_ARGS__)

#endif
