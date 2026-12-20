#include "storage.h"

#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

#include "log.h"
#include "proto.h"

static char data_dir[512];

typedef int (*record_fn)(char **f, int nf);     /* 0 = hợp lệ, -1 = sai format */

static void path_of(char *out, size_t cap, const char *file)
{
    snprintf(out, cap, "%s/%s", data_dir, file);
}

static int lock_fd = -1;

int storage_init(const char *dir)
{
    char path[600];

    snprintf(data_dir, sizeof data_dir, "%s", dir);
    if (mkdir(dir, 0755) < 0 && errno != EEXIST) {
        fprintf(stderr, "Cannot create data dir %s: %s\n", dir, strerror(errno));
        return -1;
    }
    /*
     * v1.2.1: mỗi thư mục dữ liệu chỉ một server. Hai server cùng ghi rooms.txt, items.txt thì
     * server ghi sau xóa mất dữ liệu của server kia. flock() tự nhả khi tiến trình chết (kể cả
     * crash), nên không bao giờ còn khóa "mồ côi". fd giữ mở tới khi server tắt.
     */
    path_of(path, sizeof path, "server.lock");
    lock_fd = open(path, O_RDWR | O_CREAT | O_CLOEXEC, 0644);
    if (lock_fd < 0) {
        fprintf(stderr, "Cannot open %s: %s\n", path, strerror(errno));
        return -1;
    }
    if (flock(lock_fd, LOCK_EX | LOCK_NB) < 0) {
        fprintf(stderr, "Another server is already using data dir %s (%s is locked)\n", dir, path);
        close(lock_fd);
        lock_fd = -1;
        return -1;
    }
    return 0;
}

/* Đọc từng dòng, bỏ dòng rỗng và dòng '#'. Dòng sai format thì bỏ qua, ghi [WARN] kèm số dòng. */
static void load_file(const char *file, int nfields, record_fn fn)
{
    char path[600], buf[MAX_LINE * 2];
    char *f[MAX_FIELDS];
    FILE *fp;
    int lineno = 0;

    path_of(path, sizeof path, file);
    fp = fopen(path, "r");
    if (!fp) {
        fp = fopen(path, "a");          /* thiếu file thì tạo file rỗng */
        if (fp)
            fclose(fp);
        else
            log_error("server create %s failed: %s", file, strerror(errno));
        return;
    }
    while (fgets(buf, sizeof buf, fp)) {
        size_t len = strlen(buf);
        int nf, i, bad = 0;

        lineno++;
        while (len > 0 && (buf[len - 1] == '\n' || buf[len - 1] == '\r'))
            buf[--len] = '\0';
        if (len == 0 || buf[0] == '#')
            continue;
        nf = proto_split(buf, f, MAX_FIELDS);
        if (nf != nfields)
            bad = 1;
        for (i = 0; !bad && i < nf; i++)
            if (proto_unescape(f[i]) < 0)
                bad = 1;
        if (bad || fn(f, nf) < 0)
            log_warn("server %s line %d has a bad format, skipped", file, lineno);
    }
    fclose(fp);
}

static int load_meta(char **f, int nf)
{
    (void)nf;
    if (proto_parse_int(f[0], 1, 2147483647, &next_room_id) < 0
        || proto_parse_int(f[1], 1, 2147483647, &next_item_id) < 0)
        return -1;
    return 0;
}

static int load_user(char **f, int nf)
{
    user_t *u = &users[n_users];
    long long created;

    (void)nf;
    if (n_users >= MAX_USERS || strlen(f[0]) < 3 || strlen(f[0]) > MAX_USERNAME
        || strlen(f[1]) >= sizeof u->pass_hash || proto_parse_ll(f[2], 0, 1LL << 62, &created) < 0)
        return -1;
    snprintf(u->username, sizeof u->username, "%s", f[0]);
    snprintf(u->pass_hash, sizeof u->pass_hash, "%s", f[1]);
    u->created_at = (time_t)created;
    u->online_client = -1;
    n_users++;
    return 0;
}

static int load_room(char **f, int nf)
{
    room_t *r = &rooms[n_rooms];
    long long created;
    int status;

    (void)nf;
    if (n_rooms >= MAX_ROOMS)
        return -1;
    memset(r, 0, sizeof *r);
    status = room_status_parse(f[3]);
    if (n_rooms >= MAX_ROOMS || status < 0 || proto_parse_int(f[0], 1, 2147483647, &r->id) < 0
        || strlen(f[1]) < 1 || strlen(f[1]) > MAX_NAME || strlen(f[2]) > MAX_USERNAME
        || proto_parse_ll(f[4], 0, 1LL << 62, &created) < 0)
        return -1;
    snprintf(r->name, sizeof r->name, "%s", f[1]);
    snprintf(r->owner, sizeof r->owner, "%s", f[2]);
    r->status = (room_status_t)status;
    r->created_at = (time_t)created;
    r->active_item = 0;
    r->ev_seq = 0;
    n_rooms++;
    if (r->id >= next_room_id)
        next_room_id = r->id + 1;
    return 0;
}

static int load_item(char **f, int nf)
{
    item_t *it = &items[n_items];
    long long ended;
    int status, reason;

    (void)nf;
    status = item_status_parse(f[7]);
    reason = reason_parse(f[10]);
    if (n_items >= MAX_ITEMS || status < 0 || reason < 0
        || proto_parse_int(f[0], 1, 2147483647, &it->id) < 0
        || proto_parse_int(f[1], 1, 2147483647, &it->room_id) < 0
        || strlen(f[2]) < 1 || strlen(f[2]) > MAX_NAME || strlen(f[3]) > MAX_DESC
        || proto_parse_ll(f[4], 1, MAX_PRICE, &it->start_price) < 0
        || proto_parse_ll(f[5], 0, MAX_PRICE, &it->buynow_price) < 0
        || proto_parse_int(f[6], MIN_DURATION, MAX_DURATION, &it->duration_sec) < 0
        || proto_parse_ll(f[8], 0, MAX_PRICE, &it->price) < 0
        || strlen(f[9]) > MAX_USERNAME || proto_parse_ll(f[11], 0, 1LL << 62, &ended) < 0)
        return -1;
    snprintf(it->name, sizeof it->name, "%s", f[2]);
    snprintf(it->desc, sizeof it->desc, "%s", f[3]);
    snprintf(it->leader, sizeof it->leader, "%s", strcmp(f[9], "-") == 0 ? "" : f[9]);
    it->status = (item_status_t)status;
    it->reason = (sold_reason_t)reason;
    it->ended_at = (time_t)ended;
    it->deadline = 0;
    it->warned = 0;
    n_items++;
    if (it->id >= next_item_id)
        next_item_id = it->id + 1;
    return 0;
}

/* DATA_MODEL.md mục 6, bước 2: phòng đang RUNNING khi server tắt thì kết thúc luôn */
static void cleanup_unfinished(void)
{
    time_t now = time(NULL);
    int changed = 0, ri, ii;

    for (ri = 0; ri < n_rooms; ri++) {
        if (rooms[ri].status != ROOM_RUNNING)
            continue;
        rooms[ri].status = ROOM_FINISHED;
        changed = 1;
        log_warn("room=%d was RUNNING when the server stopped, now FINISHED", rooms[ri].id);
        for (ii = 0; ii < n_items; ii++) {
            item_t *it = &items[ii];

            if (it->room_id != rooms[ri].id
                || (it->status != ITEM_ACTIVE && it->status != ITEM_PENDING))
                continue;
            it->status = ITEM_UNSOLD;
            it->price = it->start_price;
            it->leader[0] = '\0';
            it->reason = REASON_NONE;
            it->ended_at = now;
            log_warn("room=%d item=%d unfinished, now UNSOLD", rooms[ri].id, it->id);
        }
    }
    if (changed) {
        storage_save_rooms();
        storage_save_items();
    }
}

int storage_load(void)
{
    load_file("meta.txt", 2, load_meta);
    load_file("users.txt", 3, load_user);
    load_file("rooms.txt", 5, load_room);
    load_file("items.txt", 12, load_item);
    cleanup_unfinished();               /* bids.txt chỉ đọc khi cần (HISTORY) */
    return 0;
}

/* Ghi lại cả file một cách an toàn: ghi .tmp, fflush, fclose, rồi rename() (nguyên tử) */
static FILE *begin_write(const char *file, char *tmp, size_t cap)
{
    FILE *fp;

    snprintf(tmp, cap, "%s/%s.tmp", data_dir, file);
    fp = fopen(tmp, "w");
    if (!fp)
        log_error("server write %s failed: %s", file, strerror(errno));
    return fp;
}

static void end_write(FILE *fp, const char *file, const char *tmp)
{
    char path[600];
    int bad = fflush(fp) != 0 || ferror(fp);

    if (fclose(fp) != 0)
        bad = 1;
    path_of(path, sizeof path, file);
    if (bad || rename(tmp, path) < 0)
        log_error("server write %s failed: %s", file, strerror(errno));
}

static void write_line(FILE *fp, const line_t *l)
{
    fwrite(l->buf, 1, l->len, fp);
    fputc('\n', fp);
}

void storage_save_users(void)
{
    char tmp[600];
    FILE *fp = begin_write("users.txt", tmp, sizeof tmp);
    line_t l;
    int i;

    if (!fp)
        return;
    for (i = 0; i < n_users; i++) {
        line_clear(&l);
        line_str(&l, users[i].username);
        line_str(&l, users[i].pass_hash);
        line_int(&l, (long long)users[i].created_at);
        write_line(fp, &l);
    }
    end_write(fp, "users.txt", tmp);
}

void storage_save_rooms(void)
{
    char tmp[600];
    FILE *fp = begin_write("rooms.txt", tmp, sizeof tmp);
    line_t l;
    int i;

    if (!fp)
        return;
    for (i = 0; i < n_rooms; i++) {
        line_clear(&l);
        line_int(&l, rooms[i].id);
        line_str(&l, rooms[i].name);
        line_str(&l, rooms[i].owner);
        line_str(&l, room_status_name(rooms[i].status));
        line_int(&l, (long long)rooms[i].created_at);
        write_line(fp, &l);
    }
    end_write(fp, "rooms.txt", tmp);
}

void storage_save_items(void)
{
    char tmp[600];
    FILE *fp = begin_write("items.txt", tmp, sizeof tmp);
    line_t l;
    int i;

    if (!fp)
        return;
    for (i = 0; i < n_items; i++) {
        const item_t *it = &items[i];

        line_clear(&l);
        line_int(&l, it->id);
        line_int(&l, it->room_id);
        line_str(&l, it->name);
        line_str(&l, it->desc);
        line_int(&l, it->start_price);
        line_int(&l, it->buynow_price);
        line_int(&l, it->duration_sec);
        line_str(&l, item_status_name(it->status));
        line_int(&l, it->price);
        line_str(&l, it->leader[0] ? it->leader : "-");
        line_str(&l, reason_name(it->reason));
        line_int(&l, (long long)it->ended_at);
        write_line(fp, &l);
    }
    end_write(fp, "items.txt", tmp);
}

void storage_save_meta(void)
{
    char tmp[600];
    FILE *fp = begin_write("meta.txt", tmp, sizeof tmp);
    line_t l;

    if (!fp)
        return;
    line_clear(&l);
    line_int(&l, next_room_id);
    line_int(&l, next_item_id);
    write_line(fp, &l);
    end_write(fp, "meta.txt", tmp);
}

void storage_append_bid(time_t ts, int item_id, const char *user, money_t amount, const char *kind)
{
    char path[600];
    FILE *fp;
    line_t l;

    path_of(path, sizeof path, "bids.txt");
    fp = fopen(path, "a");
    if (!fp) {
        log_error("server write bids.txt failed: %s", strerror(errno));
        return;
    }
    line_clear(&l);
    line_int(&l, (long long)ts);
    line_int(&l, item_id);
    line_str(&l, user);
    line_int(&l, amount);
    line_str(&l, kind);
    write_line(fp, &l);
    if (fflush(fp) != 0 || fclose(fp) != 0)
        log_error("server write bids.txt failed: %s", strerror(errno));
}

int storage_bid_items(const char *user, int *ids, int max)
{
    char path[600], buf[512];
    char *f[MAX_FIELDS];
    FILE *fp;
    int n = 0;

    path_of(path, sizeof path, "bids.txt");
    fp = fopen(path, "r");
    if (!fp)
        return 0;
    while (n < max && fgets(buf, sizeof buf, fp)) {
        size_t len = strlen(buf);
        int nf, id, i, seen = 0;

        while (len > 0 && (buf[len - 1] == '\n' || buf[len - 1] == '\r'))
            buf[--len] = '\0';
        if (len == 0 || buf[0] == '#')
            continue;
        nf = proto_split(buf, f, MAX_FIELDS);
        if (nf != 5 || proto_unescape(f[2]) < 0 || strcmp(f[2], user) != 0
            || proto_parse_int(f[1], 1, 2147483647, &id) < 0)
            continue;
        for (i = 0; i < n && !seen; i++)
            seen = ids[i] == id;
        if (!seen)
            ids[n++] = id;
    }
    fclose(fp);
    return n;
}
