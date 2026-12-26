#pragma once
#include "lvgl.h"
#include <stdbool.h>

/* All calls are serialized by the LVGL task. Only RGB565 direct displays use
 * the board cache; the browser follows the live container implementation. */
void race_pan_cache_init(lv_obj_t **pages, int count, int width, int height, void (*render_page)(int));
bool race_pan_cache_show(int anchor, int neighbor, int offset);
void race_pan_cache_end(void);
bool race_pan_cache_active(void);
void race_pan_cache_update(int selected, bool source_changed);
