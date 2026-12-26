#pragma once
#include "lvgl.h"
#include <stdbool.h>
#include <stdint.h>

/* An opt-in, nonblocking LVGL pointer/render diagnostic. Call on the LVGL thread. */
typedef struct {
    const char *state;                  /* IDLE, RUNNING, DONE or CANCEL */
    uint32_t frames, moving_ms, max_gap_ms, elapsed_ms;
    uint32_t first_move_max_ms, moving_gap_max_ms, cached_frames;
    /* Exclusive stage totals, only for the distinct-offset frames counted above. */
    uint32_t prep_us, draw_us, flush_us, wait_us;
    uint32_t input_peak_us;
    unsigned commits;
    bool restored;
} drag_probe_result_t;

void drag_probe_init(lv_display_t *display, lv_indev_t *physical);
bool drag_probe_run(void);
void drag_probe_cancel(void);
drag_probe_result_t drag_probe_read(void);
