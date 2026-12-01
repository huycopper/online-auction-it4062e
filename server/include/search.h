#ifndef SEARCH_H
#define SEARCH_H

/* SEARCH_ITEMS, HISTORY, ROOM_RESULT (PROTOCOL.md mục 9) */

void search_cmd_items(int ci, char **f, int nf);
void search_cmd_history(int ci, char **f, int nf);
void search_cmd_room_result(int ci, char **f, int nf);

#endif
