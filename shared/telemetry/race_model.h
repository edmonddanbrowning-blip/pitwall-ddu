#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>

enum { RACE_CARS = 20, RACE_TABLE_ROWS = 8, RACE_TRACK_WIDTH = 1000, RACE_TRACK_HEIGHT = 628 };
enum { RACE_TIRES = 4, RACE_MAP_MAX_POINTS = 256 };
enum { RACE_PIT_UNKNOWN = -1, RACE_PIT_TRACK, RACE_PIT_LANE, RACE_PIT_BOX, RACE_PIT_SERVICE };
enum { RACE_GEAR_UNKNOWN = -128 };
typedef struct {
    double pressure_kpa, carcass_mid_c, min_tread_pct;
} race_tire_t;
/* Tire order is LF, RF, LR, RR. Missing numerical measurements are NAN. */
typedef struct {
    double fuel_l, water_c, oil_c;
    int pit_state;
    race_tire_t tire[RACE_TIRES];
} race_vehicle_t;
/* Missing values are NAN, except gear: -1 = reverse, 0 = neutral. */
typedef struct {
    double speed_kmh;
    int gear;
    double rpm, shift_rpm, blink_rpm;
    double current_lap_s, last_lap_s, best_lap_s;
    double tc_level, abs_level, battery_pct, voltage_v;
} race_wheel_t;
/* V6 adds laps_left to the V5 CSV order. A missing signal is NAN, including optional switches. */
typedef struct {
    double throttle_pct, brake_pct, bias_pct, abs_active, delta_s;
    double pit_limit_kph, limiter, flags, first_rpm, lap, time_left_s, laps_left;
} race_drive_t;
typedef struct {
    int id, position, completed, laps_down;
    const char *driver, *number;
    double progress, gap_s, last_s, best_s;
} race_row_t;
typedef struct {
    double elapsed_s;
    int count, player_id, track_id;
    bool live, replay, other_track;
    char track_name[64];  /* Empty selects the built-in Spa 2024 Grand Prix map. */
    race_vehicle_t vehicle;
    race_wheel_t wheel;
    race_row_t rows[RACE_CARS];
    race_drive_t drive;
} race_frame_t;
race_vehicle_t race_vehicle_unknown(void);
race_wheel_t race_wheel_unknown(void);
race_drive_t race_drive_unknown(void);
void race_sample(double elapsed_s, race_frame_t *out);
void race_track_xy(double progress, int *x, int *y);
void race_sample_grid(double elapsed_s, int count, race_frame_t *out);

/* Complete SimHub MAP1 outlines use the same lap progress as the car rows. */
bool race_map_accept(const char *line, size_t size);
void race_map_clear(void);
bool race_map_has(int track_id);
int race_map_active_id(void);
int race_map_active_count(void);
uint32_t race_map_generation(void);
void race_map_xy(int track_id, double progress, int *x, int *y);
