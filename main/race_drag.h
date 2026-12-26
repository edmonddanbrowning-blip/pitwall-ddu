#pragma once
#include "lvgl.h"
#include <stdbool.h>
#include <stdint.h>

/* All calls run on the LVGL thread. pages remains valid for the UI lifetime.
 * Pages are sibling containers, initially at x=0. Their y positions are kept.
 * prepare_page paints the latest data before the page is uncovered.
 */
void race_drag_init(lv_obj_t **pages, int count, int width, int panel_width,
                    void (*prepare_page)(int));
void race_drag_select(int page);
int race_drag_page(void);
int race_drag_other_page(void);  /* The other visible page, or -1. */
bool race_drag_active(void);
int race_drag_offset(void);      /* Anchor travel in full-screen pixels. */

void race_drag_press(int x, int y, uint32_t ms);
void race_drag_move(int x, int y, uint32_t ms);
void race_drag_release(int x, int y, uint32_t ms);
void race_drag_cancel(void);
