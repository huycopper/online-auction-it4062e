#ifndef ITEM_H
#define ITEM_H

/* ADD_ITEM, DEL_ITEM, LIST_ITEMS (PROTOCOL.md mục 6) */

int  item_find(int item_id);              /* chỉ số trong items[], -1 nếu không có */

void item_cmd_add(int ci, char **f, int nf);
void item_cmd_del(int ci, char **f, int nf);
void item_cmd_list(int ci, char **f, int nf);

#endif
