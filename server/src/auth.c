#include "auth.h"

#include <crypt.h>
#include <ctype.h>
#include <stdio.h>
#include <string.h>

#include "dispatch.h"
#include "log.h"
#include "net.h"
#include "room.h"
#include "storage.h"

int user_find(const char *username)
{
    int i;

    for (i = 0; i < n_users; i++)
        if (strcmp(users[i].username, username) == 0)
            return i;
    return -1;
}

/* 3–31 ký tự [A-Za-z0-9_], phân biệt hoa thường (PROTOCOL.md mục 3) */
static int valid_username(const char *s)
{
    size_t n = strlen(s);

    if (n < 3 || n > MAX_USERNAME)
        return 0;
    for (; *s; s++)
        if (!isalnum((unsigned char)*s) && *s != '_')
            return 0;
    return 1;
}

/*
 * v1.2.1: chống tạo tài khoản hàng loạt. Nhớ REGISTER_LOG lần đăng ký gần nhất (IP, giờ);
 * một IP đã đăng ký REGISTER_PER_IP lần trong REGISTER_WINDOW giây thì bị từ chối.
 */
#define REGISTER_LOG 512

static struct {
    char   ip[INET6_ADDRSTRLEN];
    msec_t at;
} reg_log[REGISTER_LOG];
static int reg_next;

static int register_limited(const char *ip, msec_t now)
{
    int i, n = 0;

    for (i = 0; i < REGISTER_LOG; i++)
        if (reg_log[i].at && now - reg_log[i].at < (msec_t)REGISTER_WINDOW * 1000
            && strcmp(reg_log[i].ip, ip) == 0)
            n++;
    return n >= REGISTER_PER_IP;
}

static void register_note(const char *ip, msec_t now)
{
    snprintf(reg_log[reg_next].ip, sizeof reg_log[reg_next].ip, "%s", ip);
    reg_log[reg_next].at = now;
    reg_next = (reg_next + 1) % REGISTER_LOG;
}

static int valid_password(const char *s)
{
    size_t n = strlen(s);

    return n >= 1 && n <= MAX_PASSWORD;
}

void auth_register(int ci, char **f, int nf)
{
    const char *name = f[1];
    char *pass = f[2], salt[64];
    const char *s, *h;
    user_t *u;
    line_t l;

    (void)nf;
    if (!valid_username(name) || !valid_password(pass)) {
        reply_err(ci, "E_INVALID", "Username: 3-31 chars [A-Za-z0-9_]. Password: 1-64 bytes");
        return;
    }
    if (user_find(name) >= 0) {
        reply_err(ci, "E_EXISTS", "Username already taken");
        return;
    }
    if (clients[ci].username[0]) {
        reply_err(ci, "E_ALREADY_LOGGED", "Log out first");
        return;
    }
    if (register_limited(clients[ci].ip, clock_ms())) {
        log_warn("%s REGISTER refused: %d accounts from this address in %d s", net_src(ci),
                 REGISTER_PER_IP, REGISTER_WINDOW);
        reply_err(ci, "E_RATE_LIMIT", "Too many new accounts from this address, try later");
        return;
    }
    if (n_users >= MAX_USERS) {
        reply_err(ci, "E_INTERNAL", "Server is full");
        return;
    }

    /* crypt_gensalt() và crypt() trả về vùng nhớ tĩnh: chép ngay (DATA_MODEL.md mục 7) */
    s = crypt_gensalt("$6$", 0, NULL, 0);
    if (!s || snprintf(salt, sizeof salt, "%s", s) >= (int)sizeof salt) {
        reply_err(ci, "E_INTERNAL", "Hash failed");
        return;
    }
    h = crypt(pass, salt);
    memset(pass, 0, strlen(pass));
    if (!h || h[0] == '*' || strlen(h) >= sizeof u->pass_hash) {
        reply_err(ci, "E_INTERNAL", "Hash failed");
        return;
    }

    u = &users[n_users++];
    snprintf(u->username, sizeof u->username, "%s", name);
    snprintf(u->pass_hash, sizeof u->pass_hash, "%s", h);
    u->created_at = time(NULL);
    u->online_client = -1;
    storage_save_users();
    register_note(clients[ci].ip, clock_ms());

    line_begin(&l, "OK_REGISTER");      /* REGISTER không tự đăng nhập */
    reply(ci, &l);
}

void auth_login(int ci, char **f, int nf)
{
    char *pass = f[2];
    int ui = user_find(f[1]), ok = 0, old;
    msec_t now = clock_ms();
    line_t l;

    (void)nf;
    /* v1.2.1: tài khoản đang bị khóa vì đoán mật khẩu thì không thử crypt() */
    if (ui >= 0 && users[ui].locked_until > now) {
        char msg[64];

        memset(pass, 0, strlen(pass));
        snprintf(msg, sizeof msg, "Too many failed logins, wait %lld seconds",
                 (users[ui].locked_until - now + 999) / 1000);
        reply_err(ci, "E_RATE_LIMIT", msg);
        return;
    }
    if (ui >= 0 && valid_password(pass)) {
        const char *h = crypt(pass, users[ui].pass_hash);

        ok = h && strcmp(h, users[ui].pass_hash) == 0;
    }
    memset(pass, 0, strlen(pass));
    if (!ok) {
        if (ui >= 0 && ++users[ui].login_fails >= LOGIN_FAIL_LIMIT) {
            users[ui].login_fails = 0;
            users[ui].locked_until = now + (msec_t)LOGIN_LOCK_SECONDS * 1000;
            log_warn("%s LOGIN for %s locked %d s after %d wrong passwords", net_src(ci),
                     users[ui].username, LOGIN_LOCK_SECONDS, LOGIN_FAIL_LIMIT);
        }
        /* Sai tên hay sai mật khẩu đều trả cùng một lỗi */
        reply_err(ci, "E_CREDENTIAL", "Invalid username or password");
        if (++clients[ci].login_fails >= CONN_FAIL_LIMIT) {
            log_warn("%s %d failed logins on one connection, closing", net_src(ci),
                     CONN_FAIL_LIMIT);
            net_close_after_flush(ci);
        }
        return;
    }
    if (clients[ci].username[0]) {
        reply_err(ci, "E_ALREADY_LOGGED", "This connection is already logged in");
        return;
    }

    /* P10: lần đăng nhập mới thắng, đá kết nối cũ */
    old = users[ui].online_client;
    if (old >= 0 && old != ci) {
        line_t k;

        line_begin(&k, "EVT_KICKED");
        line_str(&k, "logged in elsewhere");
        net_send(old, &k);
        log_info("%s kicked: logged in elsewhere", net_src(old));
        net_close_after_flush(old);     /* rời phòng, gỡ phiên, đóng khi đã gửi hết */
    }

    snprintf(clients[ci].username, sizeof clients[ci].username, "%s", users[ui].username);
    users[ui].online_client = ci;
    users[ui].login_fails = 0;

    line_begin(&l, "OK_LOGIN");
    line_str(&l, users[ui].username);
    line_int(&l, (long long)server_epoch);
    reply(ci, &l);
}

void auth_session_end(int ci)
{
    client_t *c = &clients[ci];
    int ui;

    if (!c->username[0])
        return;
    if (c->room_id)
        room_leave(ci);                 /* gửi EVT_USER_LEFT, lượt giá đã trả vẫn giữ */
    ui = user_find(c->username);
    if (ui >= 0 && users[ui].online_client == ci)
        users[ui].online_client = -1;
    c->username[0] = '\0';
}

void auth_logout(int ci, char **f, int nf)
{
    line_t l;

    (void)f;
    (void)nf;
    auth_session_end(ci);
    line_begin(&l, "OK_LOGOUT");        /* kết nối TCP vẫn giữ, có thể LOGIN lại */
    reply(ci, &l);
}
