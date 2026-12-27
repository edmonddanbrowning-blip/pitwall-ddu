#pragma once

#include "lvgl.h"
#include <stddef.h>

/* Only the first nine entries are dashboard roles. The boot and stripe
 * colours can repeat, and safety indicators always use fixed colours. */
enum { PIT_BG, PIT_PANEL, PIT_SELECTED, PIT_LINE, PIT_GRID, PIT_MUTED,
       PIT_ACCENT, PIT_HIGHLIGHT, PIT_ROAD, PIT_BOOT, PIT_COLORS };
typedef struct {
    const char *key, *name;
    uint32_t colors[PIT_COLORS];
    uint32_t stripe[3];
    const lv_image_dsc_t *header, *splash;
} pit_livery_t;

extern const pit_livery_t pit_themes[];
extern const unsigned pit_theme_count;
int pit_theme_lookup(const char *name, size_t length);
int pit_theme_index(void);
const pit_livery_t *pit_theme(void);
bool race_ui_set_theme(int index);
