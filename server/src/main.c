/*
 * Online Auction server, nhóm 04, IT4062E.
 *
 *   ./server <port> <data_dir> [--nc]
 *
 * --nc: để thử bằng nc. Không đóng kết nối vì im lặng 30 giây, không gửi lại
 *       event và không đóng kết nối vì thiếu ACK (nc không biết gửi ACK).
 */

#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

#include "event.h"
#include "log.h"
#include "model.h"
#include "net.h"
#include "proto.h"
#include "storage.h"

/* Biến toàn cục chỉ định nghĩa ở đây (README mục 6), file khác dùng qua model.h */
user_t   users[MAX_USERS];   int n_users;
room_t   rooms[MAX_ROOMS];   int n_rooms;
item_t   items[MAX_ITEMS];   int n_items;
int next_room_id = 1, next_item_id = 1;
time_t server_epoch;

static volatile sig_atomic_t stop_flag;

static void on_signal(int sig)
{
    (void)sig;
    stop_flag = 1;
}

int main(int argc, char **argv)
{
    int port, relaxed = 0;
    char log_path[600];
    struct sigaction sa;

    if (argc == 4 && strcmp(argv[3], "--nc") == 0)
        relaxed = 1;
    if ((argc != 3 && !relaxed) || proto_parse_int(argv[1], 1, 65535, &port) < 0) {
        fprintf(stderr, "Usage: %s <port> <data_dir> [--nc]\n", argv[0]);
        return 1;
    }

    memset(&sa, 0, sizeof sa);
    sa.sa_handler = on_signal;          /* không SA_RESTART để select() trả về EINTR */
    sigemptyset(&sa.sa_mask);
    sigaction(SIGINT, &sa, NULL);
    sigaction(SIGTERM, &sa, NULL);
    signal(SIGPIPE, SIG_IGN);           /* send() vào socket đã đóng thì báo lỗi, không kill tiến trình */

    server_epoch = time(NULL);
    if (storage_init(argv[2]) < 0)
        return 1;
    snprintf(log_path, sizeof log_path, "%s/server.log", argv[2]);
    log_open(log_path);
    if (storage_load() < 0) {
        log_close();
        return 1;
    }
    net_set_relaxed(relaxed);
    event_set_relaxed(relaxed);
    if (net_init(port) < 0) {
        log_close();
        return 1;
    }

    log_info("server start port=%d data=%s users=%d rooms=%d items=%d epoch=%lld%s",
             port, argv[2], n_users, n_rooms, n_items, (long long)server_epoch,
             relaxed ? " mode=nc" : "");
    net_run(&stop_flag);
    net_shutdown();
    event_free_all();
    log_info("server stop");
    log_close();
    return 0;
}
