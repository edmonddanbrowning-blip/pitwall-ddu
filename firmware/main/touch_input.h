#pragma once
#include "esp_lcd_touch.h"
#include "lvgl.h"

/* One GT911 reader on CPU0; LVGL consumes samples on its own CPU1 task. */
lv_indev_t *ddu_touch_input_create(lv_display_t *display,esp_lcd_touch_handle_t touch);
void ddu_touch_input_report(void);
uint32_t ddu_touch_input_timestamp_ms(void);
