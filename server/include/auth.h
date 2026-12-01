#ifndef AUTH_H
#define AUTH_H

/* REGISTER, LOGIN, LOGOUT và phiên đăng nhập (PROTOCOL.md mục 4) */

int  user_find(const char *username);     /* chỉ số trong users[], -1 nếu không có */

void auth_register(int ci, char **f, int nf);
void auth_login(int ci, char **f, int nf);
void auth_logout(int ci, char **f, int nf);

/* Dọn phiên: rời phòng, gỡ liên kết tài khoản ↔ kết nối. Gọi từ LOGOUT, bị đá, mất kết nối. */
void auth_session_end(int ci);

#endif
