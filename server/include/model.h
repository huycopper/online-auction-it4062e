#ifndef MODEL_H
#define MODEL_H

/*
 * Struct, hằng số và biến toàn cục của server, theo DATA_MODEL.md mục 1–2.
 * Field ghi "RAM" không lưu xuống file, mất khi server tắt.
 */

#include <netinet/in.h>
#include <string.h>
#include <time.h>

/* Giới hạn từ PROTOCOL.md mục 3 */
#define MAX_USERNAME   31
#define MAX_PASSWORD   64
#define MAX_NAME       100      /* tên phòng, tên vật phẩm (byte) */
#define MAX_DESC       1000
#define MAX_KEYWORD    100
#define MAX_LINE       4096     /* một dòng protocol, kể cả '\n' */
#define MAX_FIELDS     16       /* lệnh dài nhất (ADD_ITEM) có 7 field */

#define MIN_INCREMENT  10000LL
#define MAX_PRICE      1000000000000LL   /* 10^12 */
#define MIN_DURATION   60
#define MAX_DURATION   3600
#define WARN_SECONDS   30
#define EXTEND_SECONDS 30

/* Sức chứa (D3). Đầy thì trả ERR|E_INTERNAL|Server is full */
#define MAX_CLIENTS    1000     /* nhỏ hơn FD_SETSIZE (1024) */
#define MAX_USERS      1000
#define MAX_ROOMS      200
#define MAX_ITEMS      2000
#define MAX_SEARCH     50

#define OUT_BUF_LIMIT  (1 << 20) /* 1 MB */

/* v1.1: bảo đảm nhận event (PROTOCOL.md mục 8, 11) */
#define EVENT_RING          256
#define ACK_TIMEOUT         3
#define MAX_RETRIES         3
#define IDLE_TIMEOUT        30
#define CLOSE_FLUSH_TIMEOUT 2

/* v1.2: chat và auto-bid (PROTOCOL.md mục 10) */
#define MAX_CHAT       500      /* byte */
#define CHAT_HISTORY   20       /* số tin gần nhất mỗi phòng giữ để gửi cho người vào sau */
#define CHAT_BURST     5        /* tối đa ngần này tin ... */
#define CHAT_WINDOW    10       /* ... trong ngần này giây, mỗi kết nối */
#define MAX_AUTOBIDS   2000

typedef long long money_t;      /* VND, 64 bit */

typedef enum { ROOM_WAITING, ROOM_RUNNING, ROOM_FINISHED } room_status_t;
typedef enum { ITEM_PENDING, ITEM_ACTIVE, ITEM_SOLD, ITEM_UNSOLD } item_status_t;
typedef enum { REASON_NONE, REASON_AUCTION, REASON_BUYNOW } sold_reason_t;

typedef struct {
    char   username[MAX_USERNAME + 1];
    char   pass_hash[128];          /* chuỗi do crypt() trả về, gồm cả salt */
    time_t created_at;
    int    online_client;           /* RAM: chỉ số trong mảng clients, -1 nếu offline */
} user_t;

/* Một event của phòng giữ lại để gửi lại hoặc gửi bù (v1.1) */
typedef struct {
    int   seq;                      /* 0 = ô trống */
    int   item_id;                  /* món mà <seconds_left> nói tới */
    int   has_secs;                 /* 1: field cuối <seconds_left> được tính lúc gửi */
    char *line;                     /* dòng đã escape, chưa có <seconds_left> và '\n' */
} event_t;

/* Một tin chat giữ lại để gửi cho người vào phòng sau (v1.2) */
typedef struct {
    char   user[MAX_USERNAME + 1];
    time_t ts;
    char   text[MAX_CHAT + 1];
} chat_msg_t;

typedef struct {
    int           id;               /* bắt đầu từ 1 */
    char          name[MAX_NAME + 1];
    char          owner[MAX_USERNAME + 1];
    room_status_t status;
    time_t        created_at;
    int           active_item;      /* RAM: item_id đang đấu, 0 nếu không có */
    int           ev_seq;           /* RAM, v1.1: số event mới nhất của phòng */
    event_t       ring[EVENT_RING]; /* RAM, v1.1: event số k nằm ở ring[k % EVENT_RING] */
    chat_msg_t    chat[CHAT_HISTORY]; /* RAM, v1.2: tin k nằm ở chat[k % CHAT_HISTORY] */
    int           chat_count;       /* RAM, v1.2: tổng số tin đã nhận */
} room_t;

typedef struct {
    int           id;               /* duy nhất toàn hệ thống, bắt đầu từ 1 */
    int           room_id;
    char          name[MAX_NAME + 1];
    char          desc[MAX_DESC + 1];
    money_t       start_price;
    money_t       buynow_price;     /* 0 = không cho mua ngay */
    int           duration_sec;
    item_status_t status;
    money_t       price;            /* nghĩa theo status, xem bảng mục 6 PROTOCOL.md */
    char          leader[MAX_USERNAME + 1];  /* "" = chưa có ai, gửi đi thành "-" */
    sold_reason_t reason;
    time_t        ended_at;         /* 0 nếu chưa kết thúc */
    time_t        deadline;         /* RAM: chỉ có nghĩa khi ACTIVE */
    int           warned;           /* RAM: đã gửi EVT_TIME_WARNING chưa */
} item_t;

typedef struct {
    int     fd;                     /* -1 = ô trống */
    char    ip[INET6_ADDRSTRLEN];   /* để ghi log */
    int     port;
    char    in[MAX_LINE];           /* recv buffer, xem framing PROTOCOL.md mục 1 */
    size_t  in_len;
    char   *out;                    /* send buffer, cấp phát động */
    size_t  out_len, out_cap;
    char    username[MAX_USERNAME + 1];  /* "" = chưa đăng nhập */
    int     room_id;                /* 0 = không ở phòng nào */
    /* v1.1 */
    int     acked_seq;              /* số event lớn nhất client đã ACK */
    int     retries;                /* số lần đã gửi lại mà chưa có ACK */
    time_t  retry_at;               /* 0 = không chờ ACK */
    time_t  last_rx;                /* lần cuối nhận được byte nào đó */
    int     closing;                /* đang đóng: chờ gửi hết send buffer */
    time_t  close_at;
    time_t  chat_ts[CHAT_BURST];    /* v1.2: giờ của CHAT_BURST tin gần nhất, vòng tròn */
    int     chat_idx;
    int     kill;                   /* đóng ở cuối vòng lặp hiện tại */
    char    kill_reason[48];
    char    result[24];             /* mã kết quả của request đang xử lý, để ghi log */
} client_t;

/* Toàn bộ trạng thái server, định nghĩa trong main.c */
extern user_t   users[MAX_USERS];   extern int n_users;
extern room_t   rooms[MAX_ROOMS];   extern int n_rooms;
extern item_t   items[MAX_ITEMS];   extern int n_items;
extern client_t clients[MAX_CLIENTS];
extern int next_room_id, next_item_id;
extern time_t server_epoch;         /* v1.1: lúc server khởi động, gửi trong OK_LOGIN */

/* Đổi enum sang chữ trong protocol và file, và ngược lại (-1 nếu sai) */
static inline const char *room_status_name(room_status_t s)
{
    return s == ROOM_WAITING ? "WAITING" : s == ROOM_RUNNING ? "RUNNING" : "FINISHED";
}

static inline const char *item_status_name(item_status_t s)
{
    switch (s) {
    case ITEM_PENDING: return "PENDING";
    case ITEM_ACTIVE:  return "ACTIVE";
    case ITEM_SOLD:    return "SOLD";
    default:           return "UNSOLD";
    }
}

static inline const char *reason_name(sold_reason_t r)
{
    return r == REASON_AUCTION ? "AUCTION" : r == REASON_BUYNOW ? "BUYNOW" : "-";
}

static inline int room_status_parse(const char *s)
{
    if (strcmp(s, "WAITING") == 0) return ROOM_WAITING;
    if (strcmp(s, "RUNNING") == 0) return ROOM_RUNNING;
    if (strcmp(s, "FINISHED") == 0) return ROOM_FINISHED;
    return -1;
}

static inline int item_status_parse(const char *s)
{
    if (strcmp(s, "PENDING") == 0) return ITEM_PENDING;
    if (strcmp(s, "ACTIVE") == 0) return ITEM_ACTIVE;
    if (strcmp(s, "SOLD") == 0) return ITEM_SOLD;
    if (strcmp(s, "UNSOLD") == 0) return ITEM_UNSOLD;
    return -1;
}

static inline int reason_parse(const char *s)
{
    if (strcmp(s, "AUCTION") == 0) return REASON_AUCTION;
    if (strcmp(s, "BUYNOW") == 0) return REASON_BUYNOW;
    if (strcmp(s, "-") == 0) return REASON_NONE;
    return -1;
}

#endif
