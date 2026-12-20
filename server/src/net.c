#include "net.h"

#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#include "auction.h"
#include "auth.h"
#include "clock.h"
#include "dispatch.h"
#include "event.h"
#include "log.h"

client_t clients[MAX_CLIENTS];

static int listen_fd = -1;
static int relaxed;

void net_set_relaxed(int on)
{
    relaxed = on;
}

static int set_nonblocking(int fd)
{
    int flags = fcntl(fd, F_GETFL, 0);

    return flags < 0 ? -1 : fcntl(fd, F_SETFL, flags | O_NONBLOCK);
}

int net_init(int port)
{
    struct sockaddr_in addr;
    int yes = 1, i;

    for (i = 0; i < MAX_CLIENTS; i++)
        clients[i].fd = -1;

    listen_fd = socket(AF_INET, SOCK_STREAM, 0);
    if (listen_fd < 0) {
        log_error("server socket() failed: %s", strerror(errno));
        return -1;
    }
    /* Khởi động lại ngay sau khi tắt mà không bị "Address already in use" */
    setsockopt(listen_fd, SOL_SOCKET, SO_REUSEADDR, &yes, sizeof yes);

    memset(&addr, 0, sizeof addr);
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_ANY);
    addr.sin_port = htons((unsigned short)port);
    if (bind(listen_fd, (struct sockaddr *)&addr, sizeof addr) < 0) {
        log_error("server bind() port %d failed: %s", port, strerror(errno));
        return -1;
    }
    if (listen(listen_fd, 64) < 0 || set_nonblocking(listen_fd) < 0) {
        log_error("server listen() failed: %s", strerror(errno));
        return -1;
    }
    return 0;
}

const char *net_src(int ci)
{
    static char buf[128];
    const client_t *c = &clients[ci];

    snprintf(buf, sizeof buf, "fd=%d %s:%d user=%s", c->fd, c->ip, c->port,
             c->username[0] ? c->username : "-");
    return buf;
}

void net_send_text(int ci, const char *text, size_t len)
{
    client_t *c = &clients[ci];

    if (c->fd < 0 || c->kill || c->closing)
        return;
    if (c->out_len + len > OUT_BUF_LIMIT) {
        /* Client không chịu đọc. Không đóng ngay vì có thể đang giữa một vòng broadcast. */
        log_warn("%s send buffer over %d bytes, closing", net_src(ci), OUT_BUF_LIMIT);
        net_kill(ci, "send buffer full");
        return;
    }
    if (c->out_len + len > c->out_cap) {
        size_t cap = c->out_cap ? c->out_cap : 4096;
        char *p;

        while (cap < c->out_len + len)
            cap *= 2;
        p = realloc(c->out, cap);
        if (!p) {
            log_error("%s out of memory for send buffer", net_src(ci));
            net_kill(ci, "out of memory");
            return;
        }
        c->out = p;
        c->out_cap = cap;
    }
    memcpy(c->out + c->out_len, text, len);
    c->out_len += len;
}

void net_send(int ci, const line_t *l)
{
    char buf[MAX_LINE];

    if (l->overflow)
        log_warn("%s line too long, truncated", net_src(ci));
    memcpy(buf, l->buf, l->len);
    buf[l->len] = '\n';
    net_send_text(ci, buf, l->len + 1);
}

void net_kill(int ci, const char *why)
{
    client_t *c = &clients[ci];

    if (c->fd < 0 || c->kill)
        return;
    c->kill = 1;
    snprintf(c->kill_reason, sizeof c->kill_reason, "%s", why);
}

void net_close_after_flush(int ci)
{
    client_t *c = &clients[ci];

    if (c->fd < 0 || c->closing)
        return;
    auth_session_end(ci);               /* rời phòng ngay để thành viên trong phòng luôn đúng */
    c->closing = 1;
    c->close_at = clock_ms() + (msec_t)CLOSE_FLUSH_TIMEOUT * 1000;
}

/* Đóng thật những client đã bị net_kill(). Dọn phiên có thể làm client khác bị kill, nên lặp lại. */
static void reap(void)
{
    int again = 1, i;

    while (again) {
        again = 0;
        for (i = 0; i < MAX_CLIENTS; i++) {
            client_t *c = &clients[i];

            if (c->fd < 0 || !c->kill)
                continue;
            if (!c->closing)
                log_info("%s disconnected (%s)", net_src(i), c->kill_reason);
            else
                log_info("%s closed by server", net_src(i));
            auth_session_end(i);
            close(c->fd);
            free(c->out);
            memset(c, 0, sizeof *c);
            c->fd = -1;
            again = 1;
        }
    }
}

static void accept_one(msec_t now)
{
    struct sockaddr_in addr;
    socklen_t len = sizeof addr;
    int fd = accept(listen_fd, (struct sockaddr *)&addr, &len);
    int i;
    client_t *c;

    if (fd < 0) {
        if (errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR)
            log_error("server accept() failed: %s", strerror(errno));
        return;
    }
    for (i = 0; i < MAX_CLIENTS && clients[i].fd >= 0; i++)
        ;
    if (i == MAX_CLIENTS || fd >= FD_SETSIZE) {
        static const char full[] = "ERR|E_INTERNAL|Server is full\n";

        log_warn("server full, refusing connection");
        if (send(fd, full, sizeof full - 1, MSG_NOSIGNAL) < 0)
            log_warn("server could not tell refused client: %s", strerror(errno));
        close(fd);
        return;
    }
    {
        char ip[INET6_ADDRSTRLEN];
        int k, same = 0;

        inet_ntop(AF_INET, &addr.sin_addr, ip, sizeof ip);
        for (k = 0; k < MAX_CLIENTS; k++)
            if (clients[k].fd >= 0 && strcmp(clients[k].ip, ip) == 0)
                same++;
        if (same >= MAX_CONN_PER_IP) {      /* v1.2.1: một máy không chiếm hết chỗ */
            static const char many[] = "ERR|E_RATE_LIMIT|Too many connections from this address\n";

            log_warn("%s refused: %d connections already", ip, same);
            if (send(fd, many, sizeof many - 1, MSG_NOSIGNAL) < 0)
                log_warn("server could not tell refused client: %s", strerror(errno));
            close(fd);
            return;
        }
    }
    set_nonblocking(fd);

    c = &clients[i];
    memset(c, 0, sizeof *c);
    c->fd = fd;
    inet_ntop(AF_INET, &addr.sin_addr, c->ip, sizeof c->ip);
    c->port = ntohs(addr.sin_port);
    c->last_rx = now;
    c->req_tokens = REQ_BURST;
    c->req_refill_at = now;
    log_info("fd=%d %s:%d connected", fd, c->ip, c->port);
}

/* recv() rồi cắt dòng theo '\n' (PROTOCOL.md mục 1) */
static void read_client(int ci, msec_t now)
{
    client_t *c = &clients[ci];
    ssize_t n = recv(c->fd, c->in + c->in_len, sizeof c->in - c->in_len, 0);
    size_t start = 0;

    if (n == 0) {
        net_kill(ci, "closed by client");
        return;
    }
    if (n < 0) {
        if (errno != EINTR && errno != EAGAIN && errno != EWOULDBLOCK)
            net_kill(ci, strerror(errno));
        return;
    }
    c->last_rx = now;
    c->in_len += (size_t)n;

    for (;;) {
        char *nl = memchr(c->in + start, '\n', c->in_len - start);
        char *line;
        size_t len;

        if (!nl)
            break;
        *nl = '\0';
        line = c->in + start;
        len = (size_t)(nl - line);
        if (len > 0 && line[len - 1] == '\r')
            line[len - 1] = '\0';       /* P15: chấp nhận \r\n */
        start = (size_t)(nl - c->in) + 1;
        dispatch_line(ci, line);
        if (c->kill || c->closing) {
            start = c->in_len;          /* bỏ phần còn lại */
            break;
        }
    }
    memmove(c->in, c->in + start, c->in_len - start);
    c->in_len -= start;

    if (c->in_len == sizeof c->in && !c->closing) {
        line_t l;

        line_begin(&l, "ERR");
        line_str(&l, "E_SYNTAX");
        line_str(&l, "Message too long");
        net_send(ci, &l);
        log_warn("%s message too long, closing", net_src(ci));
        net_close_after_flush(ci);
    }
}

static void flush_client(int ci)
{
    client_t *c = &clients[ci];
    ssize_t n = send(c->fd, c->out, c->out_len, MSG_NOSIGNAL);

    if (n < 0) {
        if (errno != EINTR && errno != EAGAIN && errno != EWOULDBLOCK)
            net_kill(ci, strerror(errno));
        return;
    }
    memmove(c->out, c->out + n, c->out_len - (size_t)n);
    c->out_len -= (size_t)n;
}

/* Im lặng quá lâu, hoặc đang đóng và đã gửi hết */
static void housekeeping(msec_t now)
{
    int i;

    for (i = 0; i < MAX_CLIENTS; i++) {
        client_t *c = &clients[i];

        if (c->fd < 0 || c->kill)
            continue;
        if (c->closing) {
            if (c->out_len == 0 || now >= c->close_at)
                net_kill(i, "closed by server");
        } else if (!relaxed && now - c->last_rx >= (msec_t)IDLE_TIMEOUT * 1000) {
            net_kill(i, "idle timeout");
        }
    }
}


/* Timeout của select() = mốc gần nhất: deadline đấu giá, gửi lại, im lặng, đóng */
static struct timeval next_timeout(void)
{
    msec_t now = clock_ms(), next = now + 60000, wait, t;
    struct timeval tv;
    int i;

    t = auction_next_wakeup();
    if (t && t < next)
        next = t;
    t = event_next_retry();
    if (t && t < next)
        next = t;
    for (i = 0; i < MAX_CLIENTS; i++) {
        const client_t *c = &clients[i];

        if (c->fd < 0)
            continue;
        if (c->closing && c->close_at < next)
            next = c->close_at;
        else if (!c->closing && !relaxed && c->last_rx + (msec_t)IDLE_TIMEOUT * 1000 < next)
            next = c->last_rx + (msec_t)IDLE_TIMEOUT * 1000;
    }
    wait = next - now + 1;              /* thức dậy ngay sau mốc, không phải ngay trước */
    if (wait < 0)
        wait = 0;
    tv.tv_sec = (time_t)(wait / 1000);
    tv.tv_usec = (suseconds_t)((wait % 1000) * 1000);
    return tv;
}

void net_run(volatile sig_atomic_t *stop)
{
    while (!*stop) {
        fd_set rset, wset;
        int maxfd = listen_fd, i, n;
        struct timeval tv;
        msec_t now, entered, stamp;

        FD_ZERO(&rset);
        FD_ZERO(&wset);
        FD_SET(listen_fd, &rset);
        for (i = 0; i < MAX_CLIENTS; i++) {
            const client_t *c = &clients[i];

            if (c->fd < 0)
                continue;
            if (!c->closing)
                FD_SET(c->fd, &rset);
            if (c->out_len > 0)
                FD_SET(c->fd, &wset);
            if (c->fd > maxfd)
                maxfd = c->fd;
        }

        tv = next_timeout();
        entered = clock_ms();
        n = select(maxfd + 1, &rset, &wset, NULL, &tv);
        if (n < 0) {
            if (errno == EINTR)
                continue;
            log_error("server select() failed: %s", strerror(errno));
            break;
        }

        now = clock_ms();
        /*
         * v1.2.1, mốc tới của request: select() trả về gần như ngay (<= 2 ms) nghĩa là dữ liệu
         * đã nằm chờ trong lúc server bận vòng trước, nên lấy lúc gọi select(). Ngược lại select()
         * đã ngủ và thức dậy vì dữ liệu vừa tới, lấy lúc thức dậy. Mọi kết nối đọc trong vòng
         * này dùng chung một mốc, nên người được đọc sau không bị thiệt.
         */
        stamp = now - entered <= 2 ? entered : now;
        if (n > 0) {
            if (FD_ISSET(listen_fd, &rset))
                accept_one(now);
            for (i = 0; i < MAX_CLIENTS; i++) {
                client_t *c = &clients[i];

                if (c->fd >= 0 && !c->kill && !c->closing && FD_ISSET(c->fd, &rset))
                    read_client(i, stamp);
                if (c->fd >= 0 && !c->kill && c->out_len > 0 && FD_ISSET(c->fd, &wset))
                    flush_client(i);
            }
        }
        /* v1.2.1: chốt món SAU khi đã đọc hết lượt giá đang chờ, không phải trước */
        now = clock_ms();
        auction_tick(now);
        event_tick(now);
        housekeeping(now);
        reap();
    }
}

msec_t net_arrival_ms(int ci)
{
    return clients[ci].last_rx;
}

void net_shutdown(void)
{
    msec_t until = clock_ms() + (msec_t)CLOSE_FLUSH_TIMEOUT * 1000;
    int i, pending = 1;

    for (i = 0; i < MAX_CLIENTS; i++) {
        client_t *c = &clients[i];
        line_t l;

        if (c->fd < 0 || c->kill)
            continue;
        line_begin(&l, "EVT_KICKED");
        line_str(&l, "server shutdown");
        net_send(i, &l);
        c->closing = 1;
    }
    /* Cho send buffer thêm tối đa CLOSE_FLUSH_TIMEOUT giây để gửi hết */
    while (pending && clock_ms() < until) {
        fd_set wset;
        struct timeval tv = {0, 100000};
        int maxfd = -1;

        FD_ZERO(&wset);
        pending = 0;
        for (i = 0; i < MAX_CLIENTS; i++) {
            if (clients[i].fd >= 0 && !clients[i].kill && clients[i].out_len > 0) {
                FD_SET(clients[i].fd, &wset);
                if (clients[i].fd > maxfd)
                    maxfd = clients[i].fd;
                pending = 1;
            }
        }
        if (!pending || select(maxfd + 1, NULL, &wset, NULL, &tv) <= 0)
            continue;
        for (i = 0; i < MAX_CLIENTS; i++)
            if (clients[i].fd >= 0 && !clients[i].kill && FD_ISSET(clients[i].fd, &wset))
                flush_client(i);
    }
    for (i = 0; i < MAX_CLIENTS; i++) {
        if (clients[i].fd >= 0) {
            close(clients[i].fd);
            free(clients[i].out);
            clients[i].fd = -1;
        }
    }
    if (listen_fd >= 0)
        close(listen_fd);
}
