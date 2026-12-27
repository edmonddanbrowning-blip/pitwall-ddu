#include "drag_probe.h"
#include "race_drag.h"
#include "race_pan_cache.h"
#include "race_ui.h"
#include "team_boot.h"
#ifdef ESP_PLATFORM
#include "esp_timer.h"
#endif

enum { TRAVEL_MS = 1000, INPUT_PERIOD_MS = 16, SETTLE_TIMEOUT_MS = 1200 };
enum { PREP, DRAW, FLUSH, WAIT_BUFFER, STAGE_COUNT };
static struct {
    lv_display_t *display;
    lv_indev_t *physical, *pointer;
    lv_timer_t *timer;
    drag_probe_result_t result;
    uint32_t started, leg_started, released, last_frame;
    int width, home, target, last_offset;
    lv_point_t point;
    bool held, running, leg_has_frame;
    struct {
        uint32_t total_us[STAGE_COUNT], since_us;
        unsigned stage, resume;
        bool active;
    } timing;
} probe = {.result = {.state = "IDLE"}};

static uint32_t micros(void)
{
#ifdef ESP_PLATFORM
    return (uint32_t)esp_timer_get_time();
#else
    return lv_tick_get()*1000u;
#endif
}

static void stage(unsigned next, uint32_t now)
{
    probe.timing.total_us[probe.timing.stage] += now - probe.timing.since_us;
    probe.timing.stage = next;
    probe.timing.since_us = now;
}

/* The RGB port blocks inside its flush callback. LVGL may also explicitly
 * wait for a free buffer during direct-mode pre-sync or during rendering.
 * Track those intervals separately so none is charged to drawing twice. */
static void trace_stage(lv_event_t *event)
{
    lv_event_code_t code = lv_event_get_code(event);
    uint32_t now = micros();
    if (code == LV_EVENT_REFR_START) {
        probe.timing.active = probe.running && probe.held;
        probe.timing.stage = PREP;
        probe.timing.since_us = now;
        for (unsigned i=0; i<STAGE_COUNT; i++) probe.timing.total_us[i] = 0;
        return;
    }
    if (!probe.timing.active) return;
    switch (code) {
    case LV_EVENT_RENDER_START:
        stage(DRAW, now);
        break;
    case LV_EVENT_FLUSH_START:
    case LV_EVENT_FLUSH_WAIT_START:
        probe.timing.resume = probe.timing.stage;
        stage(code == LV_EVENT_FLUSH_START ? FLUSH : WAIT_BUFFER, now);
        break;
    case LV_EVENT_FLUSH_FINISH:
    case LV_EVENT_FLUSH_WAIT_FINISH:
        stage(probe.timing.resume, now);
        break;
    default: break;
    }
}

static void read_input(lv_indev_t *dev, lv_indev_data_t *data)
{
    (void)dev;
    data->point = probe.point;
    data->state = probe.held ? LV_INDEV_STATE_PRESSED : LV_INDEV_STATE_RELEASED;
}

/* RENDER_READY is emitted only when a refresh actually drew invalid areas.
 * Repeated refreshes at the same offset and the release animation are excluded. */
static void rendered(lv_event_t *event)
{
    (void)event;
    if (!probe.running || !probe.held) return;
    int x = race_drag_offset();
    if (x == probe.last_offset) return;
    if (probe.timing.active) {
        stage(probe.timing.stage, micros());
        probe.timing.active = false;
        probe.result.prep_us  += probe.timing.total_us[PREP];
        probe.result.draw_us  += probe.timing.total_us[DRAW];
        probe.result.flush_us += probe.timing.total_us[FLUSH];
        probe.result.wait_us  += probe.timing.total_us[WAIT_BUFFER];
    }
    uint32_t now = lv_tick_get(), gap = now-probe.last_frame;
    uint32_t *peak = probe.leg_has_frame ? &probe.result.moving_gap_max_ms : &probe.result.first_move_max_ms;
    if (gap > *peak) *peak = gap;
    probe.leg_has_frame = true;
    if (race_pan_cache_active()) probe.result.cached_frames++;
    if (gap > probe.result.max_gap_ms) probe.result.max_gap_ms = gap;
    probe.last_frame = now;
    probe.last_offset = x;
    probe.result.frames++;
}

static void start_leg(void)
{
    probe.target = probe.result.commits ? probe.home : (probe.home+1)%RACE_PAGE_COUNT;
    probe.leg_started = probe.last_frame = lv_tick_get();
    probe.last_offset = 0;
    probe.leg_has_frame = false;
    probe.point.x = probe.width * (probe.result.commits ? 1 : 4) / 5;
    probe.held = true;
    lv_indev_read(probe.pointer);
}

/* Defer destruction to our timer: a physical PRESSED callback is dispatched
 * before the same press reaches the screen and must not delete its event list. */
void drag_probe_cancel(void)
{
    if (!probe.running) return;
    uint32_t now = lv_tick_get();
    if (probe.held) probe.result.moving_ms += now-probe.leg_started;
    probe.running = probe.held = false;
    lv_indev_enable(probe.pointer, false);
    lv_indev_reset(probe.pointer, NULL); /* Clear the synthetic press state without a click. */
    race_ui_select_page(probe.home);
    probe.result.state = "CANCEL";
    probe.result.restored = true;
    probe.result.elapsed_ms = now-probe.started;
}

static void physical_pressed(lv_event_t *event)
{
    (void)event;
    drag_probe_cancel();
}

static void cleanup(void)
{
    lv_display_remove_event_cb_with_user_data(probe.display, trace_stage, NULL);
    lv_display_remove_event_cb_with_user_data(probe.display, rendered, NULL);
    lv_indev_remove_event_cb_with_user_data(probe.physical, physical_pressed, NULL);
    lv_indev_delete(probe.pointer);
    lv_timer_delete(probe.timer);
    probe.pointer = NULL;
    probe.timer = NULL;
}

static void progress(lv_timer_t *timer)
{
    (void)timer;
    if (!probe.running) { cleanup(); return; }
    if (lv_indev_get_state(probe.physical) == LV_INDEV_STATE_PRESSED) {
        drag_probe_cancel();
        return;
    }
    uint32_t now = lv_tick_get();
    if (probe.held) {
        uint32_t elapsed = now-probe.leg_started;
        uint32_t motion = elapsed < TRAVEL_MS ? elapsed : TRAVEL_MS;
        int travel = (int)(motion*3*(uint32_t)probe.width / (5*TRAVEL_MS));
        probe.point.x = probe.result.commits ? probe.width/5+travel : 4*probe.width/5-travel;
        uint32_t started_us = micros();
        lv_indev_read(probe.pointer);
        uint32_t cost_us = micros() - started_us;
        if (cost_us > probe.result.input_peak_us) probe.result.input_peak_us = cost_us;
        if (elapsed < TRAVEL_MS) return;
        probe.result.moving_ms += elapsed;
        uint32_t tail = now-probe.last_frame;
        if (tail > probe.result.max_gap_ms) probe.result.max_gap_ms = tail;
        probe.held = false;
        probe.released = now;
        lv_indev_read(probe.pointer);
        return;
    }
    if (race_ui_page() != probe.target || now-probe.released > SETTLE_TIMEOUT_MS) {
        drag_probe_cancel();
        return;
    }
    if (race_drag_active()) return;
    probe.result.commits++;
    if (probe.result.commits == 1) {
        start_leg();
        return;
    }
    probe.running = false;
    probe.result.state = "DONE";
    probe.result.restored = race_ui_page() == probe.home;
    probe.result.elapsed_ms = now-probe.started;
    cleanup();
}

void drag_probe_init(lv_display_t *display, lv_indev_t *physical)
{
    if (probe.timer) return;
    probe.display = display;
    probe.physical = physical;
}

bool drag_probe_run(void)
{
    if (probe.timer) return false;
    probe.result = (drag_probe_result_t){.state = "CANCEL"};
    if (!probe.display || !probe.physical || team_boot_active() || race_drag_active() ||
        lv_indev_get_state(probe.physical) == LV_INDEV_STATE_PRESSED) return false;
    probe.pointer = lv_indev_create();
    if (!probe.pointer) return false;
    lv_indev_set_display(probe.pointer, probe.display);
    lv_indev_set_type(probe.pointer, LV_INDEV_TYPE_POINTER);
    lv_indev_set_mode(probe.pointer, LV_INDEV_MODE_EVENT);
    lv_indev_set_read_cb(probe.pointer, read_input);
    probe.timer = lv_timer_create(progress, INPUT_PERIOD_MS, NULL);
    if (!probe.timer) {
        lv_indev_delete(probe.pointer); probe.pointer = NULL;
        return false;
    }
    lv_display_add_event_cb(probe.display, rendered, LV_EVENT_RENDER_READY, NULL);
    const lv_event_code_t stages[] = {
        LV_EVENT_REFR_START, LV_EVENT_RENDER_START, LV_EVENT_FLUSH_START, LV_EVENT_FLUSH_FINISH,
        LV_EVENT_FLUSH_WAIT_START, LV_EVENT_FLUSH_WAIT_FINISH
    };
    for (unsigned i=0; i<sizeof stages/sizeof stages[0]; i++)
        lv_display_add_event_cb(probe.display, trace_stage, stages[i], NULL);
    lv_indev_add_event_cb(probe.physical, physical_pressed, LV_EVENT_PRESSED, NULL);
    probe.width = lv_display_get_horizontal_resolution(probe.display);
    probe.point.y = lv_display_get_vertical_resolution(probe.display)/2;
    probe.home = race_ui_page();
    probe.running = true;
    probe.result.state = "RUNNING";
    probe.started = lv_tick_get();
    start_leg();
    return true;
}

drag_probe_result_t drag_probe_read(void)
{
    drag_probe_result_t result = probe.result;
    if (probe.running) {
        uint32_t now = lv_tick_get();
        result.elapsed_ms = now-probe.started;
        if (probe.held) result.moving_ms += now-probe.leg_started;
    }
    return result;
}
