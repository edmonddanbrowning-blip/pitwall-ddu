#pragma once

#include "lvgl.h"
#include <stdbool.h>

/* Call from the LVGL task, after the dashboard is attached to screen. */
void team_boot_start(lv_obj_t *screen);
bool team_boot_active(void);
void team_boot_finish(void);
