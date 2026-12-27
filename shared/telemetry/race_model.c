#include "race_model.h"
#include <math.h>
#include <stdint.h>
#include <string.h>
#include "spa_trace.inc"

enum { SAMPLES = 256, CYCLE = 4 };
static const double reference = 139.985;
static const double circuit_m = 7004.0;
static const struct {
    const char *number, *name;
    int completed;
    double progress, pace;
    double variation[CYCLE];
} grid[RACE_CARS] = {
    {"07", "M. Voss",    4, .825, 140.6, {-1.2, 0.4, -0.7, 1.5}},
    {"12", "J. Reyes",   4, .731, 140.2, { 0.3,-0.8,  1.0,-0.5}},
    {"31", "A. Costa",   4, .657, 141.5, {-0.4,-0.8,  1.1, 0.1}},
    {"46", "K. Lin",     4, .548, 142.1, { 0.8,-1.2, -0.5, 0.9}},
    {"88", "L. Moreau",  4, .536, 135.0, {-0.7, 0.2,  1.0,-0.5}},
    {"65", "S. Ito",     4, .422, 141.7, { 0.4, 1.3, -1.2,-0.5}},
    {"24", "R. Vale",    4, .280, 143.0, {-1.3,-0.4,  1.1, 0.6}},
    {"19", "E. Novak",   3, .137, 144.3, {-0.8, 1.2, -0.2,-0.2}},
    {"52", "M. Singh",   4, .953, 141.2, { 0.4,-0.7, 0.5,-0.2}},
    {"04", "G. Rios",    4, .891, 142.3, {-0.6, 0.8,-0.4, 0.2}},
    {"37", "T. Evans",   4, .782, 140.5, { 1.3, 0.4,-1.1,-0.6}},
    {"71", "B. Rossi",   4, .694, 141.8, {-0.5, 0.1, 0.2, 0.2}},
    {"25", "D. King",    4, .618, 141.6, { 0.6,-0.8, 0.3,-0.1}},
    {"99", "S. Weber",   4, .586, 143.0, {-0.5, 0.6, 0.3,-0.4}},
    {"08", "P. Denis",   4, .487, 141.2, {-0.8, 0.3, 0.5, 0.0}},
    {"35", "R. Davis",   4, .372, 142.6, { 0.9,-0.7, 0.2,-0.4}},
    {"86", "M. Tan",     4, .318, 144.1, {-0.6,-0.3, 0.5, 0.4}},
    {"53", "A. Chan",    4, .237, 142.0, { 0.5,-0.8, 0.5,-0.2}},
    {"11", "K. Lee",     4, .193, 143.7, {-0.8, 1.1,-0.5, 0.2}},
    {"21", "T. Cole",    4, .054, 143.8, {-0.5, 0.9,-0.5, 0.1}}
};

static double lap_length(int id, int lap)
{
    return grid[id].pace + grid[id].variation[lap % CYCLE];
}

static double lap_start(int id, int lap)
{
    double time = (lap / CYCLE) * (CYCLE * grid[id].pace);
    for (int i = 0; i < lap % CYCLE; i++) time += lap_length(id, i);
    return time;
}

static double reference_time(double progress)
{
    double index = progress * SAMPLES;
    int i = (int)index;
    if (i >= SAMPLES) return reference;
    return (spa[i].time_ms + (index-i)*(spa[i+1].time_ms - spa[i].time_ms))/1000.0;
}

race_vehicle_t race_vehicle_unknown(void)
{
    race_vehicle_t v = {.fuel_l = NAN, .water_c = NAN, .oil_c = NAN, .pit_state = RACE_PIT_UNKNOWN};
    for (int i = 0; i < RACE_TIRES; i++)
        v.tire[i] = (race_tire_t){.pressure_kpa = NAN, .carcass_mid_c = NAN, .min_tread_pct = NAN};
    return v;
}

race_drive_t race_drive_unknown(void)
{
    return (race_drive_t){
        .throttle_pct = NAN, .brake_pct = NAN, .bias_pct = NAN,
        .abs_active = NAN, .delta_s = NAN, .pit_limit_kph = NAN,
        .limiter = NAN, .flags = NAN, .first_rpm = NAN,
        .lap = NAN, .time_left_s = NAN, .laps_left = NAN
    };
}

race_wheel_t race_wheel_unknown(void)
{
    return (race_wheel_t){
        .speed_kmh = NAN, .gear = RACE_GEAR_UNKNOWN, .rpm = NAN,
        .shift_rpm = NAN, .blink_rpm = NAN, .current_lap_s = NAN,
        .last_lap_s = NAN, .best_lap_s = NAN, .tc_level = NAN,
        .abs_level = NAN, .battery_pct = NAN, .voltage_v = NAN
    };
}

static double continuous_reference_time(double distance_laps)
{
    double whole = floor(distance_laps);
    return whole * reference + reference_time(distance_laps - whole);
}

/* Estimate running load from the measured progress/time curve. */
static double speed_at(double progress, double lap_seconds)
{
    const double radius = 1.5 / SAMPLES;
    double interval_s = continuous_reference_time(progress + radius) -
                        continuous_reference_time(progress - radius);
    return (2 * radius * circuit_m * 3.6) / (interval_s * lap_seconds / reference);
}

static race_vehicle_t demo_vehicle(const race_row_t *player, double speed)
{
    /* The demo starts mid-stint. Carcass and tread are held inspection samples;
       the modeled race has no pit stops, so no later inspection is invented. */
    static const race_tire_t inspection[RACE_TIRES] = {
        {181.0, 81.7, 91.2}, {179.5, 79.2, 93.1},
        {183.0, 84.1, 89.6}, {181.4, 82.4, 90.7}
    };
    double load = speed / 270.0;
    double distance = player->completed - grid[player->id].completed +
                      player->progress - grid[player->id].progress;
    double fuel = 61.8 - 3.35*distance;
    race_vehicle_t vehicle = {
        .fuel_l = fuel >= 0 ? fuel : NAN, .water_c = 84 + 5*load,
        .oil_c = 99 + 9*load, .pit_state = RACE_PIT_TRACK
    };
    for (int i = 0; i < RACE_TIRES; i++) {
        vehicle.tire[i] = inspection[i];
        vehicle.tire[i].pressure_kpa += 2.0*load;
    }
    return vehicle;
}

static race_wheel_t demo_wheel(const race_row_t *player, double speed, double lap_time)
{
    /* Approximate a six-speed GT car using the same speed as the track model. */
    static const double gear_limit_kmh[] = {81, 116, 153, 190, 232, 279};
    int gear = 0;
    while (gear < 5 && speed > gear_limit_kmh[gear]) ++gear;
    return (race_wheel_t){
        .speed_kmh = speed, .gear = gear+1,
        .rpm = fmin(7100, 7100*speed/gear_limit_kmh[gear]),
        .shift_rpm = 6500, .blink_rpm = 6900, .current_lap_s = lap_time,
        .last_lap_s = player->last_s, .best_lap_s = player->best_s,
        .tc_level = 3, .abs_level = 3, .battery_pct = NAN, .voltage_v = 13.4
    };
}

static double crossing_time(int id, int lap, double progress)
{
    return lap_start(id, lap) + reference_time(progress) * lap_length(id, lap) / reference;
}

static double reference_progress(double seconds)
{
    double ms = 1000 * seconds;
    int lo = 0, hi = SAMPLES;
    while (hi - lo > 1) {
        int mid = (hi + lo)/2;
        if (spa[mid].time_ms <= ms) lo = mid;
        else hi = mid;
    }
    double f = (ms - spa[lo].time_ms) / (spa[hi].time_ms - spa[lo].time_ms);
    return (lo + f) / SAMPLES;
}

void race_track_xy(double progress, int *x, int *y)
{
    if (!isfinite(progress)) progress = 0;
    double index = (progress - floor(progress)) * SAMPLES;
    int i = (int)index;
    if (i >= SAMPLES) i = 0;
    double f = index-i;
    *x = (int)lround(spa[i].x + f * (spa[i+1].x-spa[i].x));
    *y = (int)lround(spa[i].y + f * (spa[i+1].y-spa[i].y));
}

static race_row_t sample_car(int id, double absolute_s)
{
    int lap = CYCLE * (int)(absolute_s / (CYCLE * grid[id].pace));
    double in_lap = absolute_s - lap_start(id, lap);
    while (in_lap >= lap_length(id, lap)) {
        in_lap -= lap_length(id, lap);
        lap++;
    }
    double best = lap_length(id, 0);
    for (int i = 1; i < lap && i < CYCLE; i++) best = fmin(best, lap_length(id, i));
    return (race_row_t){
        .id = id, .completed = lap, .driver = grid[id].name, .number = grid[id].number,
        .progress = reference_progress(in_lap * reference / lap_length(id, lap)),
        .last_s = lap_length(id, lap-1), .best_s = best
    };
}

void race_sample(double elapsed_s, race_frame_t *out)
{
    race_sample_grid(elapsed_s, RACE_CARS, out);
}

void race_sample_grid(double elapsed_s, int count, race_frame_t *out)
{
    if (count != 8 && count != RACE_CARS) count=RACE_CARS;
    if (!isfinite(elapsed_s)) elapsed_s = 0;
    elapsed_s = fmax(0, fmin(elapsed_s, 1e8));
    memset(out, 0, sizeof *out);
    out->drive = race_drive_unknown();
    out->count = count;
    out->track_id = 523;
    out->player_id = 3;
    out->elapsed_s = elapsed_s;
    double clocks[RACE_CARS];
    for (int id = 0; id < count; id++) {
        clocks[id] = crossing_time(id, grid[id].completed, grid[id].progress) + elapsed_s;
        race_row_t r = sample_car(id, clocks[id]);
        if (id == out->player_id) {
            double speed = speed_at(r.progress, lap_length(id,r.completed));
            out->vehicle = demo_vehicle(&r, speed);
            out->wheel = demo_wheel(&r, speed, clocks[id]-lap_start(id,r.completed));
            /* Demo car only. Its best lap follows the same reference curve
             * as its current lap, so compare at exactly the same progress. */
            /* The 20-car demo runs a 12-lap race. The 8-car demo has
             * 13 minutes left at the start of the replay. */
            out->drive.lap = r.completed+1;
            if (count==8) out->drive.time_left_s=fmax(0,780-elapsed_s);
            else out->drive.laps_left=fmax(0,12-out->drive.lap);
            out->drive.bias_pct = 51.0;
            out->drive.first_rpm = 5400;
            out->drive.delta_s = out->wheel.current_lap_s - reference_time(r.progress)*r.best_s/reference;
            if (fabs(out->drive.delta_s) < 0.0005) out->drive.delta_s = 0;
        }
        int i = id;
        while (i && out->rows[i-1].completed + out->rows[i-1].progress < r.completed + r.progress) {
            out->rows[i] = out->rows[i-1];
            i--;
        }
        out->rows[i] = r;
    }
    const race_row_t *leader = out->rows;
    for (int i = 0; i < count; i++) {
        race_row_t *r = &out->rows[i];
        r->position = i+1;
        double distance = leader->completed - r->completed + leader->progress - r->progress;
        r->laps_down = (int)floor(fmax(0, distance));
        r->gap_s = i ? fmax(0, clocks[leader->id] - crossing_time(leader->id, r->completed, r->progress)) : 0;
    }
}
