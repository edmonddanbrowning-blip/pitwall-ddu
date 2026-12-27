#include "board.h"
#include "race_ui.h"
#include "drag_probe.h"
#include "team_boot.h"
#include "livery.h"
#include "theme_store.h"
#include "race_packet.h"
#include "touch_input.h"
#include "driver/usb_serial_jtag.h"
#include "driver/usb_serial_jtag_vfs.h"
#include "esp_heap_caps.h"
#include "esp_lvgl_port.h"
#include "esp_psram.h"
#include "esp_timer.h"
#include "esp_app_desc.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static race_feed_t feed;
static char line[RACE_PACKET_MAX];
static size_t used;
static bool overflow;
static int64_t start_us;
static uint32_t splash_frames, splash_first_ms, splash_duration_ms;

/* Record completed LVGL refreshes so a short boot sequence can be checked
   over USB after startup without racing the enumeration of the serial port. */
static void boot_refresh(lv_event_t *event)
{
    (void)event;
    uint32_t now = (uint32_t)(esp_timer_get_time() / 1000);
    if (team_boot_active()) {
        if (!splash_frames) splash_first_ms = now;
        splash_frames++;
    } else if (splash_frames && !splash_duration_ms) {
        splash_duration_ms = now - splash_first_ms;
    }
}

static void report_tires(const race_frame_t *frame)
{
    char reply[192];
    int used = snprintf(reply, sizeof reply, "RACETIRES|%.3f", frame->elapsed_s);
    if (used < 0 || (size_t)used >= sizeof reply) return;
    for (int i = 0; i < RACE_TIRES; i++) {
        const race_tire_t *t = &frame->vehicle.tire[i];
        int n = snprintf(reply+used, sizeof reply-used, "|%.1f,%.1f,%.1f",
                         t->pressure_kpa, t->carcass_mid_c, t->min_tread_pct);
        if (n < 0 || (size_t)n >= sizeof reply-used-1) return;
        used += n;
    }
    reply[used++] = '\n';
    usb_serial_jtag_write_bytes(reply, used, pdMS_TO_TICKS(10));
}

static void report_wheel(const race_frame_t *frame)
{
    const race_wheel_t *w = &frame->wheel;
    const double gear = w->gear == RACE_GEAR_UNKNOWN ? NAN : (double)w->gear;
    char reply[224];
    int n = snprintf(reply, sizeof reply,
                     "RACEWHEEL|%.3f|%.1f,%.0f,%.0f,%.0f,%.0f,%.3f,%.3f,%.3f,%.1f,%.1f,%.2f,%.2f\n",
                     frame->elapsed_s, w->speed_kmh, gear, w->rpm, w->shift_rpm, w->blink_rpm,
                     w->current_lap_s, w->last_lap_s, w->best_lap_s, w->tc_level,
                     w->abs_level, w->battery_pct, w->voltage_v);
    if (n > 0 && (size_t)n < sizeof reply) usb_serial_jtag_write_bytes(reply, n, pdMS_TO_TICKS(10));
}

static void report_drive(const race_frame_t *frame)
{
    const race_drive_t *d = &frame->drive;
    char reply[192];
    int n = snprintf(reply, sizeof reply,
                     "RACEDRIVE|%.3f|%.0f,%.0f,%.1f,%.0f,%.3f,%.0f,%.0f,%.0f,%.0f,%.0f,%.0f\n",
                     frame->elapsed_s, d->throttle_pct, d->brake_pct, d->bias_pct, d->abs_active,
                     d->delta_s, d->pit_limit_kph, d->limiter, d->flags, d->first_rpm, d->lap,
                     d->time_left_s);
    if (n > 0 && (size_t)n < sizeof reply) usb_serial_jtag_write_bytes(reply, n, pdMS_TO_TICKS(10));
}

void *ddu_lvgl_pool_alloc(size_t size)
{
    void *pool = heap_caps_aligned_alloc(64, size, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!pool) abort();
    return pool;
}

static void refresh(lv_timer_t *timer)
{
    (void)timer;
    int64_t now_us = esp_timer_get_time();
    uint32_t now_ms = (uint32_t)(now_us / 1000);
    char chunk[512];
    bool want_status = false;
    bool want_map = false;
    bool want_theme = false;
    int next_theme = -1;
    bool want_tires = false;
    bool want_wheel = false;
    bool want_drive = false;
    bool want_boot = false;
    bool want_readout = false;
    bool want_pan_report = false;
    /* Bound work per tick so a serial burst cannot starve touch or redraw. */
    for (int n = 0; n < 10; n++) {
        int len = usb_serial_jtag_read_bytes(chunk, sizeof chunk, 0);
        if (len <= 0) break;
        for (int i = 0; i < len; i++) {
            if (chunk[i] == '\n') {
                if (!overflow) {
                    size_t len = used && line[used-1]=='\r' ? used-1 : used;
                    if (len == 9 && !memcmp(line,"RACEINFO?",9)) {
                        want_status = true;
                    } else if (len == 10 && !memcmp(line,"RACETHEME?",10)) {
                        want_theme = true;
                    } else if (len >= 7 && !memcmp(line,"THEME1|",7)) {
                        int index=pit_theme_lookup(line+7,len-7);
                        if (index>=0) next_theme=index;
                        want_theme=true;
                    } else if (len == 8 && !memcmp(line,"RACEMAP?",8)) {
                        want_map = true;
                    } else if (len >= 5 && !memcmp(line,"MAP1|",5)) {
                        race_map_accept(line, len);
                    } else if (len == 10 && !memcmp(line,"RACETIRES?",10)) {
                        want_tires = true;
                    } else if (len == 10 && !memcmp(line,"RACEWHEEL?",10)) {
                        want_wheel = true;
                    } else if (len == 10 && !memcmp(line,"RACEDRIVE?",10)) {
                        want_drive = true;
                    } else if (len == 8 && !memcmp(line,"RACEHUD?",8)) {
                        want_readout = true;
                    } else if (len == 9 && !memcmp(line,"RACEBOOT?",9)) {
                        want_boot = true;
                    } else if (len == 8 && !memcmp(line,"RACEPAN!",8)) {
                        drag_probe_run();
                        want_pan_report = true;
                    } else if (len == 8 && !memcmp(line,"RACEPAN?",8)) {
                        want_pan_report = true;
                    } else {
                        int direction = race_nav_direction(line, used);
                        if (direction) { drag_probe_cancel(); race_ui_step(direction); }
                        else race_feed_accept(&feed, line, used, now_ms);
                    }
                }
                used = 0;
                overflow = false;
            } else if (used < sizeof line) {
                line[used++] = chunk[i];
            } else {
                overflow = true;
            }
        }
    }
    if (next_theme>=0 && race_ui_set_theme(next_theme))
        theme_store_request(next_theme);
    race_frame_t frame;
    race_feed_read(&feed, now_ms, (now_us - start_us) / 1000000.0, &frame);
    race_ui_update(&frame);
    if (want_status) {
        char reply[180];
        const char *src = !frame.live ? "DEMO" : frame.replay ? "REPLAY" : "LIVE";
        int reply_len = snprintf(reply, sizeof reply, "RACEINFO|%s|%d|%s|%d|%d|%.3f|%.1f|%.1f|%.2f\n",
                esp_app_get_description()->version, race_ui_page(), src, frame.count,
                (int)frame.vehicle.pit_state, frame.elapsed_s, frame.vehicle.oil_c,
                frame.vehicle.water_c, frame.vehicle.fuel_l);
        if (reply_len > 0 && (size_t)reply_len < sizeof reply)
            usb_serial_jtag_write_bytes(reply, reply_len, pdMS_TO_TICKS(10));
    }
    if (want_theme) {
        char reply[80];
        int n=snprintf(reply,sizeof reply,"RACETHEME|%s|%s\n",pit_theme()->key,theme_store_status());
        if (n>0 && (size_t)n<sizeof reply)
            usb_serial_jtag_write_bytes(reply,n,pdMS_TO_TICKS(10));
    }
    if (want_map) {
        char reply[80];
        int n = snprintf(reply, sizeof reply, "RACEMAP|%d|%d|%u\n",
                         race_map_active_id(), race_map_active_count(), (unsigned)race_map_generation());
        if (n > 0 && (size_t)n < sizeof reply)
            usb_serial_jtag_write_bytes(reply, n, pdMS_TO_TICKS(10));
    }
    if (want_tires) report_tires(&frame);
    if (want_wheel) report_wheel(&frame);
    if (want_drive) report_drive(&frame);
    if (want_pan_report) {
        const drag_probe_result_t p = drag_probe_read();
        char reply[192];
        int n = snprintf(reply, sizeof reply, "RACEPAN|%s|%u|%u|%u|%u|%u|%d|%u|%u|%u|%u|%u|%u|%u|%u\n", p.state,
                         (unsigned)p.frames, (unsigned)p.moving_ms, (unsigned)p.max_gap_ms,
                         (unsigned)p.elapsed_ms, p.commits, p.restored ? 1 : 0,
                         (unsigned)p.first_move_max_ms, (unsigned)p.moving_gap_max_ms, (unsigned)p.cached_frames,
                         (unsigned)p.prep_us, (unsigned)p.draw_us, (unsigned)p.flush_us,
                         (unsigned)p.wait_us, (unsigned)p.input_peak_us);
        if (n > 0 && (size_t)n < sizeof reply) usb_serial_jtag_write_bytes(reply, n, pdMS_TO_TICKS(10));
    }
    if (want_readout) {
        char reply[128];
        int n = race_ui_readout(reply, sizeof reply);
        if (n > 0 && (size_t)n < sizeof reply)
            usb_serial_jtag_write_bytes(reply, n, pdMS_TO_TICKS(10));
    }
    if (want_boot) {
        char reply[96];
        int n = snprintf(reply, sizeof reply, "RACEBOOT|%s|%u|%u|%s\n",
                         esp_app_get_description()->version, (unsigned)splash_frames,
                         (unsigned)splash_duration_ms, team_boot_active() ? "ACTIVE" : "DONE");
        if (n > 0 && (size_t)n < sizeof reply) usb_serial_jtag_write_bytes(reply, n, pdMS_TO_TICKS(10));
    }
}

void app_main(void)
{
    if (esp_psram_get_size() < 8 * 1024 * 1024) abort();
    usb_serial_jtag_driver_config_t usb = {.rx_buffer_size = 12288, .tx_buffer_size = 2048};
    if (!usb_serial_jtag_is_driver_installed()) ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&usb));
    usb_serial_jtag_vfs_use_driver();
    race_ui_set_theme(theme_store_load());
    esp_lcd_panel_handle_t panel;
    esp_lcd_touch_handle_t touch;
    ESP_ERROR_CHECK(board_init(&panel, &touch));
    lvgl_port_cfg_t port = ESP_LVGL_PORT_INIT_CONFIG();
    port.task_stack = 20480;
    port.task_affinity = 1;
    port.task_max_sleep_ms = 20;
    port.timer_period_ms = 2;
    ESP_ERROR_CHECK(lvgl_port_init(&port));
    const lvgl_port_display_cfg_t display_cfg = {
        .panel_handle = panel, .buffer_size = BOARD_WIDTH * BOARD_HEIGHT, .double_buffer = true,
        .hres = BOARD_WIDTH, .vres = BOARD_HEIGHT, .color_format = LV_COLOR_FORMAT_RGB565,
        .flags = {.buff_spiram = true, .direct_mode = true}
    };
    const lvgl_port_display_rgb_cfg_t rgb = {.flags = {.bb_mode = true, .avoid_tearing = true}};
    lv_display_t *display = lvgl_port_add_disp_rgb(&display_cfg, &rgb);
    if (!display || !lvgl_port_lock(0)) abort();
    lv_display_set_default(display);
    lv_timer_set_period(lv_display_get_refr_timer(display), BOARD_LVGL_REFRESH_MS);
    race_ui_create(lv_screen_active());
    start_us = esp_timer_get_time();
    refresh(NULL);
    team_boot_start(lv_screen_active());
    lv_display_add_event_cb(display, boot_refresh, LV_EVENT_RENDER_READY, NULL);
    lv_refr_now(display);
    ESP_ERROR_CHECK(board_backlight(true));
    lv_indev_t *input = ddu_touch_input_create(display, touch);
    if (!input) abort();
    race_ui_set_input_clock(input, ddu_touch_input_timestamp_ms);
    drag_probe_init(display, input);
    lv_timer_create(refresh, 50, NULL);
    lvgl_port_unlock();
    theme_store_run();
}
