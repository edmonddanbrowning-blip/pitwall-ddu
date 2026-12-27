#include "race_drag.h"
#include "race_pan_cache.h"
#include <stdlib.h>
#include <string.h>

enum { SLOP = 8, FLICK_DISTANCE = 32, VELOCITY_WINDOW_MS = 90, SAMPLE_COUNT = 12 };
typedef enum { IDLE, PRESSED, VERTICAL, HORIZONTAL, SETTLING } phase_t;
typedef struct { int x; uint32_t ms; } motion_sample_t;
static struct {
    lv_obj_t **pages;
    int count, width, panel_width;
    void (*prepare)(int);
    /* page is the logical selection. During a committed animation the anchor
     * is still the outgoing page, until both pages reach the end of the slide. */
    int page, anchor, neighbor, offset;
    int press_x, press_y, press_offset;
    phase_t phase;
    motion_sample_t history[SAMPLE_COUNT];
    unsigned samples;
} drag;

static void visibility(lv_obj_t *p, bool visible)
{
    if (visible == !lv_obj_has_flag(p, LV_OBJ_FLAG_HIDDEN)) return;
    if (visible) lv_obj_remove_flag(p, LV_OBJ_FLAG_HIDDEN);
    else lv_obj_add_flag(p, LV_OBJ_FLAG_HIDDEN);
}

static void position_pair(int x)
{
    if (x == drag.offset) return;
    int neighbor = -1;
    if (x < 0) neighbor = (drag.anchor + 1) % drag.count;
    if (x > 0) neighbor = (drag.anchor + drag.count - 1) % drag.count;
    /* Keep the original full-screen gesture thresholds. Move only the
     * clipped right-hand panel, with the same scale in both render paths. */
    int shift = (abs(x)*drag.panel_width + drag.width/2)/drag.width;
    if (x && !shift) shift=1;
    if (x<0) shift=-shift;
    if (race_pan_cache_show(drag.anchor, neighbor, shift)) {
        drag.neighbor = neighbor;
        drag.offset = x;
        return;
    }
    const bool changed = neighbor != drag.neighbor;
    if (changed && drag.neighbor >= 0) visibility(drag.pages[drag.neighbor], false);
    drag.neighbor = neighbor;
    drag.offset = x;
    if (neighbor >= 0) {
        if (changed && drag.prepare) drag.prepare(neighbor);
        lv_obj_set_x(drag.pages[neighbor], shift + (x < 0 ? drag.panel_width : -drag.panel_width));
        if (changed) visibility(drag.pages[neighbor], true);
    }
    lv_obj_set_x(drag.pages[drag.anchor], shift);
}

static void place_selected(void)
{
    race_pan_cache_end();
    if (drag.anchor != drag.page) visibility(drag.pages[drag.anchor], false);
    if (drag.neighbor >= 0 && drag.neighbor != drag.page)
        visibility(drag.pages[drag.neighbor], false);
    lv_obj_set_x(drag.pages[drag.page], 0);
    visibility(drag.pages[drag.page], true);
    drag.anchor = drag.page;
    drag.neighbor = -1;
    drag.offset = 0;
    drag.phase = IDLE;
    if (drag.prepare) drag.prepare(drag.page);
}

static void animate_x(void *var, int32_t value)
{
    (void)var;
    position_pair((int)value);
}

static void animation_finished(lv_anim_t *animation)
{
    (void)animation;
    place_selected();
}

static void settle(bool commit)
{
    int target = 0;
    if (commit && drag.neighbor >= 0) {
        drag.page = drag.neighbor;
        target = drag.offset < 0 ? -drag.width : drag.width;
    }
    int remaining = abs(target - drag.offset);
    if (!remaining) { place_selected(); return; }
    drag.phase = SETTLING;
    lv_anim_t animation;
    lv_anim_init(&animation);
    lv_anim_set_var(&animation, &drag);
    lv_anim_set_exec_cb(&animation, animate_x);
    lv_anim_set_values(&animation, drag.offset, target);
    lv_anim_set_duration(&animation, (uint32_t)(90 + 145 * remaining / drag.width));
    lv_anim_set_path_cb(&animation, lv_anim_path_ease_out);
    lv_anim_set_completed_cb(&animation, animation_finished);
    if (!lv_anim_start(&animation)) place_selected();
}

void race_drag_init(lv_obj_t **pages, int count, int width, int panel_width,
                    void (*prepare_page)(int))
{
    lv_anim_delete(&drag, animate_x);
    memset(&drag, 0, sizeof drag);
    drag.pages = pages;
    drag.count = count;
    drag.width = width;
    drag.panel_width = panel_width;
    drag.prepare = prepare_page;
    drag.neighbor = -1;
    for (int i = 0; i < count; i++) visibility(pages[i], i == 0);
    if (count > 0) race_drag_select(0);
}

void race_drag_select(int page)
{
    if (page < 0 || page >= drag.count) return;
    if (drag.phase == SETTLING) lv_anim_delete(&drag, animate_x);
    drag.page = page;
    place_selected();
}

int race_drag_page(void) { return drag.page; }
int race_drag_other_page(void)
{
    return drag.page == drag.anchor ? drag.neighbor : drag.anchor;
}
bool race_drag_active(void)
{
    return drag.phase == HORIZONTAL || drag.phase == SETTLING || drag.offset != 0;
}
int race_drag_offset(void) { return drag.offset; }

/* Only the latest short window determines a fling. A reversal discards the
 * preceding direction, and a finger held still expires the last impulse. */
static void remember(int x, uint32_t ms)
{
    unsigned n = drag.samples;
    motion_sample_t *h = drag.history;
    if (n && x == h[n-1].x) return;
    if (n >= 2 && (x > h[n-1].x) != (h[n-1].x > h[n-2].x)) {
        h[0] = h[n-1]; n = 1;
    }
    unsigned skip = 0;
    while (skip < n && ms - h[skip].ms > VELOCITY_WINDOW_MS) skip++;
    if (n - skip >= SAMPLE_COUNT) skip++;
    if (skip) { n -= skip; memmove(h, h+skip, n*sizeof *h); }
    h[n++] = (motion_sample_t){x, ms};
    drag.samples = n;
}

static int fling(uint32_t ms)
{
    if (drag.samples < 2) return 0;
    motion_sample_t first = drag.history[0], last = drag.history[drag.samples-1];
    uint32_t span = ms - first.ms;
    if (ms-last.ms > VELOCITY_WINDOW_MS || span > VELOCITY_WINDOW_MS || span == 0) return 0;
    int distance = last.x-first.x;
    if (abs(distance) < 16 || abs(distance)*2 < (int)span) return 0;
    return distance > 0 ? 1 : -1;
}

void race_drag_press(int x, int y, uint32_t ms)
{
    if (drag.count < 2 || drag.width <= 0) return;
    if (drag.phase == SETTLING) {
        lv_anim_delete(&drag, animate_x);
        /* Grab the moving pair in place. If the previous release committed,
         * express the same two x coordinates relative to its selected page. */
        if (drag.anchor != drag.page) {
            drag.neighbor = drag.anchor;
            drag.anchor = drag.page;
            drag.offset += drag.offset < 0 ? drag.width : -drag.width;
        }
    } else if (drag.phase != IDLE) return;
    drag.press_offset = drag.offset;
    drag.press_x = x; drag.press_y = y;
    drag.samples = 0;
    remember(x, ms);
    drag.phase = PRESSED;
}

void race_drag_move(int x, int y, uint32_t ms)
{
    if (drag.phase != PRESSED && drag.phase != HORIZONTAL) return;
    int dx = x-drag.press_x, dy = y-drag.press_y;
    remember(x, ms);
    if (drag.phase == PRESSED) {
        if (abs(dy) >= SLOP && abs(dy)*3 > abs(dx)*4) {
            drag.phase = VERTICAL;
            return;
        }
        if (abs(dx) < SLOP || abs(dx)*3 < abs(dy)*4) return;
        drag.phase = HORIZONTAL;
    }
    int desired = drag.press_offset + dx;
    if (desired > drag.width) desired = drag.width;
    if (desired < -drag.width) desired = -drag.width;
    position_pair(desired);
}

void race_drag_release(int x, int y, uint32_t ms)
{
    if (drag.phase != PRESSED && drag.phase != HORIZONTAL && drag.phase != VERTICAL) return;
    race_drag_move(x, y, ms);
    int v = fling(ms), sign = drag.offset > 0 ? 1 : -1;
    int travel = x-drag.press_x;
    bool commit = drag.phase == HORIZONTAL && drag.offset != 0 && travel*sign > 0 &&
                  (v != -sign) &&
                  (abs(drag.offset) >= drag.width/8 ||
                   (v == sign && abs(drag.offset) >= FLICK_DISTANCE));
    settle(commit);
}

void race_drag_cancel(void)
{
    if (drag.phase == PRESSED || drag.phase == HORIZONTAL || drag.phase == VERTICAL)
        settle(false);
}
