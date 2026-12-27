#include "race_packet.h"
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

#define PIT "40,80,90,0,?,80,100,?,81,99,?,82,98,?,83,97"
#define WHEEL "128.4,2,6766,6800,7200,12.345,?,?,3,3,?,13.40"
#define DRIVE "100,0,51.0,0,-0.012,72,0,2,6000,7,?"
#define CAR "0,2,64,YOU,6,0.5,0,1,140.1,139.5"
#define OTHER "1,1,9,OTHER,6,0.6,0,0,142,141"
#define PREFIX "RACE5|523|100.000|0|" PIT "|" WHEEL "|"

static bool accept_line(race_feed_t *feed, const char *line, uint32_t clock)
{
    return race_feed_accept(feed, line, strlen(line), clock);
}

static void unknown(race_drive_t d)
{
    assert(isnan(d.throttle_pct) && isnan(d.brake_pct) && isnan(d.bias_pct));
    assert(isnan(d.abs_active) && isnan(d.delta_s) && isnan(d.pit_limit_kph));
    assert(isnan(d.limiter) && isnan(d.flags) && isnan(d.first_rpm));
    assert(isnan(d.lap) && isnan(d.time_left_s) && isnan(d.laps_left));
}

static void test_sources(void)
{
    race_feed_t feed = {0};
    race_frame_t f;
    race_feed_read(&feed, 0, 10, &f);
    assert(!f.live && f.count == RACE_CARS);
    assert(f.drive.bias_pct == 51 && f.drive.first_rpm == 5400);
    assert(isfinite(f.drive.delta_s) && f.drive.delta_s > 0);
    assert(isnan(f.drive.abs_active) && isnan(f.drive.flags) && isnan(f.drive.throttle_pct));
    /* A real packet without these fields must clear all demo-only values. */
    assert(accept_line(&feed, "RACE1|523|0|-1", 9));
    race_feed_read(&feed, 9, 10, &f);
    unknown(f.drive);
    assert(accept_line(&feed, "REPLAY5|523|100.000|0|" PIT "|" WHEEL "|" DRIVE "|" OTHER "|" CAR "\r\n", 10));
    race_feed_read(&feed, 10, 0, &f);
    assert(f.live && f.replay && f.count == 2 && f.vehicle.fuel_l == 40);
    assert(f.wheel.gear == 2 && f.wheel.rpm == 6766 && f.wheel.current_lap_s == 12.345);
    assert(f.wheel.last_lap_s == 140.1 && f.wheel.best_lap_s == 139.5);
    race_drive_t d = f.drive;
    assert(d.throttle_pct == 100 && d.brake_pct == 0 && d.bias_pct == 51);
    assert(d.abs_active == 0 && d.delta_s == -0.012 && d.pit_limit_kph == 72);
    assert(d.limiter == 0 && d.flags == 2 && d.first_rpm == 6000);
    assert(d.lap == 7 && isnan(d.time_left_s));

    race_feed_read(&feed, 10 + RACE_TIMEOUT_MS, 0, &f);
    assert(f.drive.lap == 7);
    race_feed_read(&feed, 11 + RACE_TIMEOUT_MS, 0, &f);
    assert(f.live && !f.count && f.player_id < 0 && isnan(f.wheel.rpm));
    unknown(f.drive);
    assert(accept_line(&feed, PREFIX DRIVE, 3000));
    race_feed_read(&feed, 3001, 0, &f);
    assert(f.live && !f.replay && !f.count && f.drive.bias_pct == 51);
    assert(accept_line(&feed, "RACE1|523|0|-1", 3010));
    unknown(feed.frame.drive);
    assert(accept_line(&feed, "RACE5|523|100|-1|" PIT "|" WHEEL "|" DRIVE "|" OTHER, 3020));
    race_feed_read(&feed, 3020, 0, &f);
    assert(f.count == 1 && isnan(f.wheel.last_lap_s) && isnan(f.vehicle.oil_c));
    unknown(f.drive);
}

static void test_legacy_and_laps(void)
{
    race_feed_t feed = {0};
    race_frame_t f;
    const char *legacy[] = {
        "RACE1|523|100|0|" CAR,
        "REPLAY2|523|100|0|110,3,5400,40,25,0,80,90|" CAR,
        "RACE3|523|100|0|" PIT "|" CAR,
        "REPLAY4|523|100|0|" PIT "|" WHEEL "|" CAR
    };
    for (unsigned i = 0; i < sizeof legacy / sizeof *legacy; i++) {
        assert(accept_line(&feed, PREFIX DRIVE, 10));
        assert(accept_line(&feed, legacy[i], 11));
        race_feed_read(&feed, 12, 0, &f);
        unknown(f.drive);
        assert(f.wheel.last_lap_s == 140.1 && f.wheel.best_lap_s == 139.5);
    }
    assert(accept_line(&feed, "RACE5|252:Park|100|0|" PIT
                       "|110,3,5400,6800,7200,0,138.5,0,3,3,?,13|" DRIVE "|" CAR, 30));
    race_feed_read(&feed, 31, 0, &f);
    assert(f.other_track && f.wheel.last_lap_s == 138.5 && f.wheel.best_lap_s == 139.5);
    assert(accept_line(&feed, PREFIX DRIVE "|" OTHER, 32));
    race_feed_read(&feed, 33, 0, &f);
    assert(isnan(f.wheel.last_lap_s) && isnan(f.wheel.best_lap_s));
}

static void test_bounds(void)
{
    race_feed_t feed = {0};
    assert(accept_line(&feed, PREFIX "?,?,?,?,?,?,?,?,?,?,?", 10));
    unknown(feed.frame.drive);
    assert(accept_line(&feed, PREFIX "0,0,0,0,-86400,0,0,0,0,0,0", 11));
    assert(feed.frame.drive.delta_s == -86400 && feed.frame.drive.time_left_s == 0);
    assert(accept_line(&feed, PREFIX "100,100,100,1,86400,1200,1,4294967295,40000,100000,604799", 12));
    race_drive_t d = feed.frame.drive;
    assert(d.brake_pct == 100 && d.abs_active == 1 && d.limiter == 1);
    assert(d.flags == UINT32_MAX && d.lap == 100000 && d.time_left_s == 604799);
    const char *bad[] = {
        "RACE5|523|100|0|" PIT "|" WHEEL,
        "RACE6|523|100|0|" PIT "|" WHEEL "|" DRIVE,
        PREFIX DRIVE ",1", PREFIX "1,2,3,0,5,6,0,8,9,10",
        PREFIX "101,0,0,0,0,0,0,0,0,0,0", PREFIX "0,-1,0,0,0,0,0,0,0,0,0",
        PREFIX "0,0,nan,0,0,0,0,0,0,0,0", PREFIX "0,0,0,0.5,0,0,0,0,0,0,0",
        PREFIX "0,0,0,0,-86401,0,0,0,0,0,0", PREFIX "0,0,0,0,0,1201,0,0,0,0,0",
        PREFIX "0,0,0,0,0,0,2,0,0,0,0", PREFIX "0,0,0,0,0,0,0,4294967296,0,0,0",
        PREFIX "0,0,0,0,0,0,0,-1,0,0,0", PREFIX "0,0,0,0,0,0,0,2.5,0,0,0",
        PREFIX "0,0,0,0,0,0,0,0,40001,0,0", PREFIX "0,0,0,0,0,0,0,0,0,2.5,0",
        PREFIX "0,0,0,0,0,0,0,0,0,100001,0", PREFIX "0,0,0,0,0,0,0,0,0,0,604800"
    };
    for (unsigned i = 0; i < sizeof bad / sizeof *bad; i++) {
        assert(!accept_line(&feed, bad[i], 15));
        assert(feed.received_ms == 12 && feed.frame.drive.flags == UINT32_MAX);
    }
}

int main(void)
{
    test_sources();
    test_legacy_and_laps();
    test_bounds();
    race_feed_t feed = {0};
    #define SESSION "RACE6|523|100|0|" PIT "|" WHEEL "|" DRIVE ","
    assert(accept_line(&feed, SESSION "12|" CAR, 60));
    assert(feed.frame.drive.laps_left==12 && feed.frame.drive.lap==7 && !feed.frame.replay);
    assert(accept_line(&feed, "REPLAY6|523|100|0|" PIT "|" WHEEL "|" DRIVE ",0|" CAR, 61));
    assert(feed.frame.drive.laps_left==0 && feed.frame.replay);
    assert(!accept_line(&feed, SESSION "32767", 62));
    assert(!accept_line(&feed, SESSION "-1", 62));
    assert(!accept_line(&feed, SESSION "1.5", 62));
    assert(!accept_line(&feed, SESSION "2,3", 62));
    assert(feed.received_ms==61 && feed.frame.drive.laps_left==0);
    assert(accept_line(&feed, SESSION "?", 63));
    assert(isnan(feed.frame.drive.laps_left));
    assert(accept_line(&feed, SESSION "32766", 64));
    assert(accept_line(&feed, PREFIX DRIVE, 65));
    assert(isnan(feed.frame.drive.laps_left));
    puts("PASS v6 race limits, v5 drive fields, ranges, source changes, v1-v4 compatibility and lap fallback");
    return 0;
}
