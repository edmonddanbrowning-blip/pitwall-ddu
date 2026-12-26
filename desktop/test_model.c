#include "race_packet.h"
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

static void check_tires_unknown(race_vehicle_t v)
{
    assert(v.pit_state == RACE_PIT_UNKNOWN);
    for (int i = 0; i < RACE_TIRES; i++) {
        assert(isnan(v.tire[i].pressure_kpa));
        assert(isnan(v.tire[i].carcass_mid_c));
        assert(isnan(v.tire[i].min_tread_pct));
    }
}

static void check_vehicle_unknown(race_vehicle_t v)
{
    assert(isnan(v.fuel_l) && isnan(v.water_c) && isnan(v.oil_c));
    check_tires_unknown(v);
}

static void check_wheel_unknown(race_wheel_t w)
{
    assert(isnan(w.speed_kmh) && w.gear == RACE_GEAR_UNKNOWN && isnan(w.rpm));
    assert(isnan(w.shift_rpm) && isnan(w.blink_rpm));
    assert(isnan(w.current_lap_s) && isnan(w.last_lap_s) && isnan(w.best_lap_s));
    assert(isnan(w.tc_level) && isnan(w.abs_level) && isnan(w.voltage_v) && isnan(w.battery_pct));
}

static void check_wheel_packets(void)
{
    const char *pit = "0,?,?,2,?,80,100,160,81,98,?,?,97,?,?,96";
    const char *row = "20,2,83,BLUE,4,0.13,0,12.1,149.5,145.0";
    char packet[512];
    race_feed_t feed = {0};
    race_frame_t f;
    snprintf(packet, sizeof packet,
             "REPLAY4|123:Park|21|20|%s|158.2,4,6801,6500,6980,15.836,148.723,140.01,3,0,?,13.4|%s", pit, row);
    assert(race_feed_accept(&feed, packet, strlen(packet), 510));
    race_feed_read(&feed, 511, 0, &f);
    race_wheel_t w = f.wheel;
    assert(f.count == 1 && f.replay && f.other_track && !strcmp(f.track_name,"Park"));
    assert(f.vehicle.fuel_l == 0 && f.vehicle.pit_state == RACE_PIT_BOX && f.vehicle.tire[1].pressure_kpa == 160);
    assert(w.speed_kmh == 158.2 && w.gear == 4 && w.rpm == 6801 && w.shift_rpm == 6500 && w.blink_rpm == 6980);
    assert(w.current_lap_s == 15.836 && w.last_lap_s == 148.723 && w.best_lap_s == 140.01);
    assert(w.tc_level == 3 && w.abs_level == 0 && isnan(w.battery_pct) && w.voltage_v == 13.4);

    const char *bad[] = {
        "100,3,6000,6500,7000,12,?,?,0,3,101,13.4",   /* SOC outside percent scale */
        "100,3.5,6000,6500,7000,12,?,?,0,3,98,13.4",
        "100,3,6000,6500,7000,12,?,?,0.3,3,98,13.4",
        "100,3,6000,6500,7000,12,?,?,0,3,98",
        "100,3,6000,6500,7000,12,?,?,0,3,98,13.4,1",
        "100,3,inf,6500,7000,12,?,?,0,3,98,13.4"
    };
    for (size_t i=0; i<sizeof bad/sizeof bad[0]; i++) {
        snprintf(packet, sizeof packet, "RACE4|523|22|20|%s|%s", pit, bad[i]);
        assert(!race_feed_accept(&feed, packet, strlen(packet), 512));
        assert(feed.received_ms == 510 && feed.frame.wheel.rpm == 6801);
    }
    snprintf(packet, sizeof packet,"RACE4|523|22|20|%s|0,0,0,?,?,0,?,?,0,0,0,?|%s",pit,row);
    assert(race_feed_accept(&feed, packet, strlen(packet), 513));
    w = feed.frame.wheel;
    assert(w.gear == 0 && w.speed_kmh == 0 && w.rpm == 0 && w.current_lap_s == 0);
    assert(w.battery_pct == 0 && isnan(w.voltage_v) && isnan(w.last_lap_s) && isnan(w.best_lap_s));
    snprintf(packet, sizeof packet,"REPLAY2|523|23|20|2,-1,1300,53,0,0,80,90|%s", row);
    assert(race_feed_accept(&feed, packet, strlen(packet), 514));
    w = feed.frame.wheel;
    assert(w.gear == -1 && w.speed_kmh == 2 && w.rpm == 1300 && w.last_lap_s == 149.5 && w.best_lap_s == 145.0);
    assert(isnan(w.current_lap_s) && isnan(w.shift_rpm) && isnan(w.voltage_v) && isnan(w.battery_pct));
    snprintf(packet, sizeof packet,"RACE3|523|24|3|%s|%s",pit,row);
    assert(race_feed_accept(&feed, packet, strlen(packet), 515));
    check_wheel_unknown(feed.frame.wheel);  /* The only standings row belongs to a different car. */
    snprintf(packet, sizeof packet,"RACE4|523|25|-1|%s|180,4,6800,6500,7000,16,120,119,2,3,?,13",pit);
    assert(race_feed_accept(&feed, packet, strlen(packet), 516));
    check_wheel_unknown(feed.frame.wheel);
    check_vehicle_unknown(feed.frame.vehicle);
    race_feed_read(&feed, 6516, 0, &f);
    check_wheel_unknown(f.wheel);
}

int main(void)
{
    race_frame_t f, previous = {0};
    race_row_t last_by_id[RACE_CARS] = {0};
    int passes = 0, crossings = 0, wheel_laps = 0, shift_samples = 0, blink_samples = 0;
    double lowest_pressure = 1000, highest_pressure = 0;
    for (int tick = 0; tick <= 1800; tick++) {
        race_sample(tick * 0.5, &f);
        assert(!f.live && f.count == RACE_CARS);
        assert(!f.other_track && !*f.track_name);
        race_vehicle_t v = f.vehicle;
        assert(v.pit_state == RACE_PIT_TRACK && v.fuel_l > 0);
        assert(v.water_c > 60 && v.oil_c > v.water_c);
        assert(tick == 0 || v.fuel_l < previous.vehicle.fuel_l);
        lowest_pressure = fmin(lowest_pressure, v.tire[0].pressure_kpa);
        highest_pressure = fmax(highest_pressure, v.tire[0].pressure_kpa);
        for (int k = 0; k < RACE_TIRES; k++) {
            race_tire_t t = v.tire[k];
            assert(t.pressure_kpa > 100 && t.pressure_kpa < 300);
            assert(t.min_tread_pct > 0 && t.min_tread_pct <= 100);
            assert(t.carcass_mid_c > 50 && t.carcass_mid_c < 120);
            if (tick) {
                assert(t.min_tread_pct == previous.vehicle.tire[k].min_tread_pct);
                assert(t.carcass_mid_c == previous.vehicle.tire[k].carcass_mid_c);
            }
        }
        assert(f.rows[0].gap_s == 0 && f.rows[0].laps_down == 0);
        unsigned ids = 0;
        for (int i = 0; i < f.count; i++) {
            race_row_t r = f.rows[i];
            assert(r.id >= 0 && r.id < RACE_CARS && !(ids & (1u << r.id)));
            ids |= 1u << r.id;
            assert(r.position == i + 1 && r.progress >= 0 && r.progress < 1);
            assert(r.completed >= 0 && r.gap_s >= 0);
            assert(r.last_s > 0 && r.best_s > 0 && r.best_s <= r.last_s + 0.001);
            if (r.id == f.player_id) {
                const race_wheel_t *w = &f.wheel;
                assert(w->speed_kmh > 40 && w->speed_kmh < 320 && w->gear >= 1 && w->gear <= 6);
                assert(w->rpm > 1500 && w->rpm <= 7100 && w->blink_rpm > w->shift_rpm);
                if (w->rpm >= w->shift_rpm) ++shift_samples;
                if (w->rpm >= w->blink_rpm) ++blink_samples;
                assert(w->current_lap_s >= 0 && w->current_lap_s < 150);
                assert(w->last_lap_s == r.last_s && w->best_lap_s == r.best_s);
                assert(f.drive.bias_pct == 51 && f.drive.first_rpm < w->shift_rpm);
                assert(isfinite(f.drive.delta_s) && fabs(f.drive.delta_s) < 3);
                if (w->current_lap_s < .5) assert(fabs(f.drive.delta_s) < .02);
                assert(w->tc_level == 3 && w->abs_level == 3 && w->voltage_v == 13.4 && isnan(w->battery_pct));
                if (tick && last_by_id[r.id].completed == r.completed)
                    assert(fabs(w->current_lap_s - previous.wheel.current_lap_s - .5) < .000001);
                else if (tick) { assert(w->current_lap_s < .5 && previous.wheel.current_lap_s > 130); wheel_laps++; }
            }
            if (tick) {
                race_row_t old = last_by_id[r.id];
                assert(r.completed + r.progress >= old.completed + old.progress - 1e-8);
                if (r.completed > old.completed) crossings++;
                else assert(fabs(r.last_s - old.last_s) < 0.001);
                if (previous.rows[i].id != r.id) passes++;
            }
            int x, y;
            race_track_xy(r.progress, &x, &y);
            assert(x >= 0 && x <= RACE_TRACK_WIDTH && y >= 0 && y <= RACE_TRACK_HEIGHT);
            last_by_id[r.id] = r;
        }
        previous = f;
    }
    assert(passes > 0 && crossings >= RACE_CARS && wheel_laps > 0 && shift_samples > 0 && blink_samples > 0);
    assert(highest_pressure-lowest_pressure > 0.5);
    int x0, y0, x1, y1;
    race_track_xy(0, &x0, &y0); race_track_xy(1, &x1, &y1);
    assert(x0 == x1 && y0 == y1);

    race_feed_t feed = {0};
    const char *line = "REPLAY1|523|12|63|63,0,3,A DRIVER,4,0.4,-1,-1,-1,140.5";
    uint32_t near_wrap = UINT32_MAX - 10;
    assert(race_feed_accept(&feed, line, strlen(line), near_wrap));
    race_feed_read(&feed, 30, 0, &f);
    assert(f.live && f.replay && f.rows[0].position == 0 && f.rows[0].id == 63);
    assert(!strcmp(f.rows[0].driver, "A DRIVER") && f.rows[0].gap_s < 0);
    check_vehicle_unknown(f.vehicle);
    assert(race_nav_direction("NAV1|NEXT\r\n", 11) == 1);
    assert(race_nav_direction("NAV1|PREV\r", 10) == -1);
    assert(race_nav_direction("NAV1|PREV\n", 10) == -1);
    assert(race_nav_direction("NAV1|NEXT", 9) == 1);
    assert(!race_nav_direction("NAV1|NEXTZ", 10));
    assert(!race_nav_direction("NAV1|NEXT\n\n", 11));
    assert(!race_nav_direction("NAV1\0NEXT", 9));
    assert(!race_nav_direction(NULL, 9));
    assert(!race_feed_accept(&feed, "NAV1|NEXT", 9, 41) && feed.received_ms == near_wrap);
    const char *live2 = "RACE2|523|14|63|8.6,-1,1800,42.5,0,14,-1,?";
    assert(race_feed_accept(&feed, live2, strlen(live2), 50));
    race_feed_read(&feed, 51, 0, &f);
    assert(f.live && !f.replay && f.count == 0 && f.player_id == 63);
    assert(f.vehicle.fuel_l == 42.5);
    assert(f.vehicle.water_c == -1 && isnan(f.vehicle.oil_c));
    check_tires_unknown(f.vehicle);
    const char *replay2 = "REPLAY2|523|15|63|0,0,0,0,?,?,?,0|63,0,3,A DRIVER,4,0.4,-1,-1,-1,140.5";
    assert(race_feed_accept(&feed, replay2, strlen(replay2), 60));
    race_feed_read(&feed, 61, 0, &f);
    assert(f.replay && f.count == 1 && f.vehicle.oil_c == 0 && f.vehicle.fuel_l == 0);
    check_tires_unknown(f.vehicle);
    const char *invalid[] = {"RACE1|bad|1|1", "RACE1|523|1|1|",
                             "RACE2|523|1|1", "RACE2|523|1|1|?,?,?,42,100,0,99",
                             "RACE2|523|1|1|0,4.5,0,0,0,0,0,0", "RACE2|523|1|1|10,2,2200,40,0,101,90,99",
                             "REPLAY2|523|1|1|inf,2,1000,40,0,10,90,99",
                             "RACE1|523|nan|1", "RACE1|523|2|0|1,1,1,A,2,0.4,0,0,120,110|1,2,3,B,1,0.2,0,2,122,111"};
    for (unsigned i = 0; i < sizeof invalid / sizeof invalid[0]; i++)
        assert(!race_feed_accept(&feed, invalid[i], strlen(invalid[i]), 40));
    race_feed_read(&feed, 100, 0, &f);
    assert(f.replay && f.elapsed_s == 15 && f.count == 1 && f.vehicle.oil_c == 0);
    race_feed_read(&feed, 3000, 0, &f);
    assert(f.live && f.count == 0);
    check_vehicle_unknown(f.vehicle);
    char other[] = "RACE2|25:Monza - GP|23|63|88,3,4000,30,60,0,90,101|63,1,7,ROSSI,3,0.2,0,0,110,105";
    assert(race_feed_accept(&feed, other, strlen(other), 3001));
    memset(other, '-', sizeof other-1);  /* Simulate reusing the serial line buffer. */
    race_feed_read(&feed, 3001, 0, &f);
    assert(f.live && f.other_track && !strcmp(f.track_name, "Monza - GP"));
    assert(f.rows[0].position == 1 && f.vehicle.oil_c == 101);
    race_feed_read(&feed, 5002, 0, &f);
    assert(f.other_track && !strcmp(f.track_name, "Monza - GP") && !f.count);
    check_vehicle_unknown(f.vehicle);
    const char *other_spa = "REPLAY2|523:Spa - Endurance|23|63|88,3,4000,30,60,0,90,101";
    assert(race_feed_accept(&feed, other_spa, strlen(other_spa), 5003));
    race_feed_read(&feed, 5003, 0, &f);
    assert(f.replay && f.other_track && !strcmp(f.track_name, "Spa - Endurance"));
    const char *bad_tracks[] = {"25", "0:Monza", "2.5:Monza", "25:", "1:  ", "3:Bad\tName"};
    char track_packet[160];
    for (unsigned i = 0; i < sizeof bad_tracks / sizeof bad_tracks[0]; i++) {
        snprintf(track_packet, sizeof track_packet, "RACE2|%s|1|0|?,?,?,?,?,?,?,?", bad_tracks[i]);
        assert(!race_feed_accept(&feed, track_packet, strlen(track_packet), 5004));
    }
    char long_name[65];
    memset(long_name, 'M', 64);
    long_name[64] = 0;
    snprintf(track_packet, sizeof track_packet, "RACE2|42:%s|0|0|?,?,?,?,?,?,?,?", long_name);
    assert(!race_feed_accept(&feed, track_packet, strlen(track_packet), 5004));
    long_name[63] = 0;
    snprintf(track_packet, sizeof track_packet, "RACE2|42:%s|0|0|?,?,?,?,?,?,?,?", long_name);
    assert(race_feed_accept(&feed, track_packet, strlen(track_packet), 5004));
    assert(!strcmp(feed.frame.track_name, long_name));
    const char *old_named = "RACE1|25:Monza|0|-1";
    assert(!race_feed_accept(&feed, old_named, strlen(old_named), 5004));
    const char *partial = "REPLAY2|523|16|63|75.5,?,?,?,?,?,?,?";
    assert(race_feed_accept(&feed, partial, strlen(partial), 5005));
    race_feed_read(&feed, 5005, 0, &f);
    check_vehicle_unknown(f.vehicle);
    assert(!f.other_track && !*f.track_name);
    assert(isnan(f.vehicle.water_c) && isnan(f.vehicle.fuel_l));
    const char *spectator = "RACE2|523|0|-1|90,3,1800,50,0,0,94,101";
    assert(race_feed_accept(&feed, spectator, strlen(spectator), 5006));
    race_feed_read(&feed, 5006, 0, &f);
    check_vehicle_unknown(f.vehicle);
    assert(race_feed_accept(&feed, "RACE1|523|0|-1", strlen("RACE1|523|0|-1"), 5007));
    race_feed_read(&feed, 5007, 0, &f);
    assert(f.live && f.count == 0);
    check_vehicle_unknown(f.vehicle);
    const char *pit = "REPLAY3|523|25|1|44.12,83.6,91.1,3,180,72,94,181,73,95,182,74,96,183,75,97"
                      "|1,2,64,PLAYER,6,0.42,0,3.8,142.5,139.1";
    assert(race_feed_accept(&feed, pit, strlen(pit), 5100));
    race_feed_read(&feed, 5110, 0, &f);
    assert(f.replay && f.count == 1 && f.vehicle.pit_state == RACE_PIT_SERVICE);
    assert(f.vehicle.fuel_l == 44.12 && f.vehicle.water_c == 83.6 && f.vehicle.oil_c == 91.1);
    for (int i = 0; i < RACE_TIRES; i++) {
        assert(f.vehicle.tire[i].pressure_kpa == 180+i);
        assert(f.vehicle.tire[i].carcass_mid_c == 72+i);
        assert(f.vehicle.tire[i].min_tread_pct == 94+i);
    }
    const char *invalid_pit[] = {
        "RACE3|523|1|1|0,80,90,0,0,80,0,0,80,0,0,80,0,0,80",
        "RACE3|523|1|1|0,80,90,0,0,80,0,0,80,0,0,80,0,0,80,0,",
        "RACE3|523|1|1|0,80,90,4,0,80,0,0,80,0,0,80,0,0,80,0",
        "RACE3|523|1|1|0,80,90,1.1,0,80,0,0,80,0,0,80,0,0,80,0",
        "RACE3|523|1|1|0,80,90,1,0,80,0,0,80,0,0,80,0,0,80,101",
        "RACE3|523|1|1|0,80,90,1,-1,80,0,0,80,0,0,80,0,0,80,0",
        "RACE3|523|1|1|0,80,90,1,0,nan,0,0,80,0,0,80,0,0,80,0"
    };
    for (unsigned i = 0; i < sizeof invalid_pit/sizeof invalid_pit[0]; i++)
        assert(!race_feed_accept(&feed, invalid_pit[i], strlen(invalid_pit[i]), 5140));
    assert(feed.received_ms == 5100 && feed.frame.vehicle.tire[3].min_tread_pct == 97);
    const char *mix = "RACE3|44:Monza - GP|2|63|0,?,-2,?,?,0,100,0,?,0,?,23.2,?,181,?,?";
    assert(race_feed_accept(&feed, mix, strlen(mix), 5150));
    race_feed_read(&feed, 5160, 0, &f);
    assert(!f.replay && f.other_track && f.player_id == 63 && !f.count);
    assert(f.vehicle.fuel_l == 0 && isnan(f.vehicle.water_c) && f.vehicle.oil_c == -2);
    assert(f.vehicle.pit_state == RACE_PIT_UNKNOWN);
    assert(isnan(f.vehicle.tire[0].pressure_kpa) && f.vehicle.tire[0].carcass_mid_c == 0);
    assert(f.vehicle.tire[0].min_tread_pct == 100 && f.vehicle.tire[1].min_tread_pct == 0);
    assert(f.vehicle.tire[1].pressure_kpa == 0 && f.vehicle.tire[2].carcass_mid_c == 23.2);
    assert(f.vehicle.tire[3].pressure_kpa == 181 && isnan(f.vehicle.tire[3].min_tread_pct));
    race_feed_read(&feed, 7151, 0, &f);
    check_vehicle_unknown(f.vehicle);
    assert(f.other_track && !strcmp(f.track_name,"Monza - GP"));
    const char *no_player = "RACE3|523|1|-1|40,80,90,2,181,80,90,180,80,90,181,80,90,180,80,90";
    assert(race_feed_accept(&feed, no_player, strlen(no_player), 7200));
    check_vehicle_unknown(feed.frame.vehicle);
    assert(race_feed_accept(&feed, pit, strlen(pit), 7300));
    assert(race_feed_accept(&feed, live2, strlen(live2), 7400));
    check_tires_unknown(feed.frame.vehicle);
    assert(feed.frame.vehicle.fuel_l == 42.5);
    check_wheel_packets();
    printf("Model: 1801 frames, %d rank-slot changes, %d crossings, %d shift and %d blink samples. "
           "Wheel display, four-wheel pit data, protocols v1-v4 and timeout checks passed.\n",
           passes, crossings, shift_samples, blink_samples);
    return 0;
}
