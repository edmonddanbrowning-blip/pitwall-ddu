#pragma once
#include "race_model.h"
#include <stddef.h>
#include <stdint.h>

#define RACE_PACKET_MAX 3072
#define RACE_TIMEOUT_MS 2000

typedef struct {
    race_frame_t frame;
    char names[RACE_CARS][20];
    char numbers[RACE_CARS][8];
    uint32_t received_ms;
    bool active;
} race_feed_t;

/* One complete ASCII frame per HTTP response or LF-terminated serial line.
   V3 inserts fuel_l,water_c,oil_c,pit_state then pressure_kpa,carcass_mid_c,
   min_tread_pct for each of LF, RF, LR, RR, all in one CSV field after the
   player id. V4 adds speed_kmh,gear,rpm,shift_rpm,blink_rpm,current_lap_s,
   last_lap_s,best_lap_s,tc_level,abs_level,battery_pct,voltage_v in a
   second CSV field. V5 adds a third CSV field before the car rows with
   throttle_pct,brake_pct,bias_pct,abs_active,delta_s,pit_limit_kph,limiter,
   flags,first_rpm,lap,time_left_s. V6 appends laps_left to this same CSV
   field (0..32766 or '?'). The number of car fields does not change.
   RACEDRIVE? still returns the first 11 measurements
   in the same order, with nan for an unknown value. On input, '?' marks
   one unavailable channel. V2 includes speed,
   gear, rpm, fuel and engine temperatures. V1 has standings only. */
bool race_feed_accept(race_feed_t *feed, const char *data, size_t size, uint32_t now);
void race_feed_read(const race_feed_t *feed, uint32_t now, double demo_time, race_frame_t *out);
/* Relative navigation is independent of the telemetry feed. 0 means no match. */
int race_nav_direction(const char *line, size_t size);
