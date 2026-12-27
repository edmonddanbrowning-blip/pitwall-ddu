#include "race_packet.h"
#include <math.h>
#include <stdlib.h>
#include <string.h>

int race_nav_direction(const char *line, size_t size)
{
    if (!line || size < 9 || size > 11) return 0;
    if (line[size-1] == '\n') size--;
    if (line[size-1] == '\r') size--;
    if (size != 9) return 0;
    if (!memcmp(line, "NAV1|NEXT", 9)) return 1;
    if (!memcmp(line, "NAV1|PREV", 9)) return -1;
    return 0;
}

static char *field(char **cursor, char delimiter)
{
    char *start = *cursor;
    if (!start) return NULL;
    char *end = strchr(start, delimiter);
    if (end) *end++ = '\0';
    *cursor = end;
    return start;
}

static bool number(char *text, double min, double max, double *out)
{
    if (!text || !*text) return false;
    char *end;
    double value = strtod(text, &end);
    if (*end || !isfinite(value) || value < min || value > max) return false;
    *out = value;
    return true;
}

static bool integer(char *text, int min, int max, int *out)
{
    double value;
    if (!number(text, min, max, &value) || value != (int)value) return false;
    *out = (int)value;
    return true;
}

static bool copy_label(char *dst, size_t size, const char *src)
{
    if (!src || !*src || strlen(src) >= size) return false;
    for (const char *p = src; *p; p++)
        if ((unsigned char)*p < 32 || (unsigned char)*p > 126) return false;
    strcpy(dst, src);
    return true;
}

static bool read_track(const char *text, int version, race_frame_t *frame)
{
    if (!text) return false;
    if (strcmp(text, "523") == 0) { frame->track_id = 523; return true; }
    if (version < 2) return false;
    size_t digits = strspn(text, "0123456789");
    if (!digits || digits > 10 || text[digits] != ':') return false;
    unsigned long track_id = strtoul(text, NULL, 10);
    if (!track_id || track_id > INT32_MAX) return false;
    frame->track_id = (int)track_id;
    const char *name = text + digits + 1;
    if (!name[strspn(name, " ")] || !copy_label(frame->track_name, sizeof frame->track_name, name))
        return false;
    /* A named layout, including a different Spa configuration, has no baked map. */
    frame->other_track = true;
    return true;
}

/* A '?' represents one unavailable measurement. Zero and subzero temperatures
   are real measurements and must not be treated as missing. */
static bool measurement(char **cursor, double min, double max, double *out)
{
    char *text = field(cursor, ',');
    if (text && strcmp(text, "?") == 0) {
        *out = NAN;
        return true;
    }
    return number(text, min, max, out);
}

static bool read_gear(char **cursor, int *gear)
{
    double n;
    if (!measurement(cursor, -1, 15, &n)) return false;
    if (isfinite(n)) {
        if (n != (int)n) return false;
        *gear = (int)n;
    }
    return true;
}

static bool read_legacy_vehicle(char *cursor, race_vehicle_t *v, race_wheel_t *w)
{
    double unused;
    if (!measurement(&cursor, 0, 1200, &w->speed_kmh) ||
        !read_gear(&cursor, &w->gear) ||
        !measurement(&cursor, 0, 40000, &w->rpm) ||
        !measurement(&cursor, 0, 2000, &v->fuel_l) ||
        !measurement(&cursor, 0, 100, &unused) ||
        !measurement(&cursor, 0, 100, &unused) ||
        !measurement(&cursor, -100, 350, &v->water_c) ||
        !measurement(&cursor, -100, 350, &v->oil_c) || cursor) return false;
    return true;
}

static bool read_level(char **cursor, double *value)
{
    return measurement(cursor, 0, 99, value) &&
           (!isfinite(*value) || *value == (int)*value);
}

static bool read_wheel(char *cursor, race_wheel_t *w)
{
    return measurement(&cursor, 0, 1200, &w->speed_kmh) &&
           read_gear(&cursor, &w->gear) &&
           measurement(&cursor, 0, 40000, &w->rpm) &&
           measurement(&cursor, 0, 40000, &w->shift_rpm) &&
           measurement(&cursor, 0, 40000, &w->blink_rpm) &&
           measurement(&cursor, 0, 86400, &w->current_lap_s) &&
           measurement(&cursor, 0, 86400, &w->last_lap_s) &&
           measurement(&cursor, 0, 86400, &w->best_lap_s) &&
           read_level(&cursor, &w->tc_level) && read_level(&cursor, &w->abs_level) &&
           measurement(&cursor, 0, 100, &w->battery_pct) &&
           measurement(&cursor, 0, 100, &w->voltage_v) && !cursor;
}

/* Retain the full unsigned flag mask, including bit 31. */
static bool drive_integer(char **cursor, double maximum, double *value)
{
    return measurement(cursor, 0, maximum, value) &&
           (isnan(*value) || *value == floor(*value));
}

static bool read_drive(char *cursor, race_drive_t *d, int version)
{
    d->laps_left=NAN;
    return measurement(&cursor, 0, 100, &d->throttle_pct) &&
           measurement(&cursor, 0, 100, &d->brake_pct) &&
           measurement(&cursor, 0, 100, &d->bias_pct) &&
           drive_integer(&cursor, 1, &d->abs_active) &&
           measurement(&cursor, -86400, 86400, &d->delta_s) &&
           measurement(&cursor, 0, 1200, &d->pit_limit_kph) &&
           drive_integer(&cursor, 1, &d->limiter) &&
           drive_integer(&cursor, UINT32_MAX, &d->flags) &&
           measurement(&cursor, 0, 40000, &d->first_rpm) &&
           drive_integer(&cursor, 100000, &d->lap) &&
           measurement(&cursor, 0, 604799, &d->time_left_s) &&
           (version<6 || drive_integer(&cursor, 32766, &d->laps_left)) && !cursor;
}

static bool read_pit_status(char *cursor, race_vehicle_t *v)
{
    double state;
    if (!measurement(&cursor, 0, 2000, &v->fuel_l) ||
        !measurement(&cursor, -100, 350, &v->water_c) ||
        !measurement(&cursor, -100, 350, &v->oil_c) ||
        !measurement(&cursor, RACE_PIT_TRACK, RACE_PIT_SERVICE, &state)) return false;
    if (isfinite(state)) {
        if (state != (int)state) return false;
        v->pit_state = (int)state;
    }
    for (int i = 0; i < RACE_TIRES; i++) {
        race_tire_t *t = &v->tire[i];
        if (!measurement(&cursor, 0, 2000, &t->pressure_kpa) ||
            !measurement(&cursor, -100, 350, &t->carcass_mid_c) ||
            !measurement(&cursor, 0, 100, &t->min_tread_pct)) return false;
    }
    return !cursor;
}

static bool read_row(char *cursor, race_feed_t *next, int i)
{
    race_row_t *r = &next->frame.rows[i];
    if (!integer(field(&cursor, ','), 0, 63, &r->id) ||
        !integer(field(&cursor, ','), 0, 64, &r->position) ||
        !copy_label(next->numbers[i], sizeof next->numbers[i], field(&cursor, ',')) ||
        !copy_label(next->names[i], sizeof next->names[i], field(&cursor, ',')) ||
        !integer(field(&cursor, ','), -1, 100000, &r->completed) ||
        !number(field(&cursor, ','), -1, 1, &r->progress) ||
        !integer(field(&cursor, ','), -1, 100000, &r->laps_down) ||
        !number(field(&cursor, ','), -1, 1e7, &r->gap_s) ||
        !number(field(&cursor, ','), -1, 86400, &r->last_s) ||
        !number(field(&cursor, ','), -1, 86400, &r->best_s) || cursor) return false;
    for (int j = 0; j < i; j++)
        if (next->frame.rows[j].id == r->id || (r->position &&
            (!next->frame.rows[j].position || next->frame.rows[j].position >= r->position)))
            return false;
    return true;
}

bool race_feed_accept(race_feed_t *feed, const char *data, size_t size, uint32_t now)
{
    char buf[RACE_PACKET_MAX + 1];
    if (!data || !size || size > RACE_PACKET_MAX || memchr(data, 0, size)) return false;
    memcpy(buf, data, size);
    while (size && (buf[size-1] == '\n' || buf[size-1] == '\r')) size--;
    buf[size] = '\0';
    char *cursor = buf;
    const char *source = field(&cursor, '|');
    bool replay = strncmp(source, "REPLAY", 6) == 0;
    if (!replay && strncmp(source, "RACE", 4) != 0) return false;
    const char *suffix = source + (replay ? 6 : 4);
    if (suffix[0] < '1' || suffix[0] > '6' || suffix[1]) return false;
    int version = suffix[0] - '0';
    race_feed_t next = {0};
    if (!read_track(field(&cursor, '|'), version, &next.frame) ||
        !number(field(&cursor, '|'), 0, 1e8, &next.frame.elapsed_s) ||
        !integer(field(&cursor, '|'), -1, 63, &next.frame.player_id)) return false;
    next.frame.vehicle = race_vehicle_unknown();
    next.frame.wheel = race_wheel_unknown();
    if (version == 2 && !read_legacy_vehicle(field(&cursor, '|'), &next.frame.vehicle, &next.frame.wheel)) return false;
    if (version >= 3 && !read_pit_status(field(&cursor, '|'), &next.frame.vehicle)) return false;
    if (version >= 4 && !read_wheel(field(&cursor, '|'), &next.frame.wheel)) return false;
    if (version >= 5 && !read_drive(field(&cursor, '|'), &next.frame.drive, version)) return false;
    if (version < 5 || next.frame.player_id < 0) next.frame.drive = race_drive_unknown();
    if (next.frame.player_id < 0) {
        next.frame.vehicle = race_vehicle_unknown();
        next.frame.wheel = race_wheel_unknown();
    }
    while (cursor) {
        int i = next.frame.count;
        if (i >= RACE_CARS || !read_row(field(&cursor, '|'), &next, i)) return false;
        const race_row_t *r = &next.frame.rows[i];
        if (version < 4 && r->id == next.frame.player_id) {
            if (r->last_s > 0) next.frame.wheel.last_lap_s = r->last_s;
            if (r->best_s > 0) next.frame.wheel.best_lap_s = r->best_s;
        }
        next.frame.count++;
    }
    next.frame.live = true;
    next.frame.replay = replay;
    next.active = true;
    next.received_ms = now;
    *feed = next;
    for (int i = 0; i < feed->frame.count; i++) {
        feed->frame.rows[i].number = feed->numbers[i];
        feed->frame.rows[i].driver = feed->names[i];
    }
    return true;
}

void race_feed_read(const race_feed_t *feed, uint32_t now, double demo_time, race_frame_t *out)
{
    if (!feed->active) {
        race_sample(demo_time, out);
    } else if (now - feed->received_ms <= RACE_TIMEOUT_MS) {
        *out = feed->frame;
        /* Preserve the wire measurements in feed. Fill only missing times
           in the displayed snapshot, using this car in this frame. */
        race_wheel_t *w = &out->wheel;
        for (int i = 0; i < out->count; ++i) {
            const race_row_t *row = &out->rows[i];
            if (row->id != out->player_id) continue;
            if (!(w->last_lap_s > 0) && row->last_s > 0 && row->last_s < 86400)
                w->last_lap_s = row->last_s;
            if (!(w->best_lap_s > 0) && row->best_s > 0 && row->best_s < 86400)
                w->best_lap_s = row->best_s;
            break;
        }
        out->live = true;
    } else {
        memset(out, 0, sizeof *out);
        out->player_id = -1;
        out->live = true;
        out->other_track = feed->frame.other_track;
        out->track_id = feed->frame.track_id;
        memcpy(out->track_name, feed->frame.track_name, sizeof out->track_name);
        out->vehicle = race_vehicle_unknown();
        out->wheel = race_wheel_unknown();
        out->drive = race_drive_unknown();
    }
}
