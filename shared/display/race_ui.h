#pragma once
#include "lvgl.h"
#include "race_model.h"

typedef enum {
    RACE_PAGE_WHEEL, RACE_PAGE_TIMING, RACE_PAGE_MAP, RACE_PAGE_COUNT
} race_page_t;

void race_ui_create(lv_obj_t *screen);
void race_ui_update(const race_frame_t *frame);
void race_ui_select_page(int page);
void race_ui_step(int direction);
int race_ui_page(void);
void race_ui_cancel_touch(void);
void race_ui_set_input_clock(lv_indev_t *device, uint32_t (*clock_ms)(void));
int race_ui_readout(char *reply, size_t size);
