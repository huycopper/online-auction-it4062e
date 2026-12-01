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

    line_begin(&l, "OK_REGISTER");      /* REGISTER không tự đăng nhập */
    reply(ci, &l);
}

void auth_login(int ci, char **f, int nf)
{
    char *pass = f[2];
    int ui = user_find(f[1]), ok = 0, old;
    line_t l;

    (void)nf;
    if (ui >= 0 && valid_password(pass)) {
        const char *h = crypt(pass, users[ui].pass_hash);

        ok = h && strcmp(h, users[ui].pass_hash) == 0;
    }
    memset(pass, 0, strlen(pass));
    if (!ok) {
        /* Sai tên hay sai mật khẩu đều trả cùng một lỗi */
        reply_err(ci, "E_CREDENTIAL", "Invalid username or password");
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
