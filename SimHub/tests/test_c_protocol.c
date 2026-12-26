#include "race_packet.h"
#include "race_model.h"
#include <math.h>
#include <stdio.h>
#include <string.h>

int main(int argc, char **argv)
{
    if (argc < 2) {
        fprintf(stderr, "Usage: test_c_protocol <generated_packets.txt>\n");
        return 2;
    }
    FILE *fp = fopen(argv[1], "r");
    if (!fp) {
        fprintf(stderr, "Cannot open %s\n", argv[1]);
        return 2;
    }

    race_feed_t feed;
    memset(&feed, 0, sizeof feed);
    char line[4096];
    int map_chunks = 0;
    int map_commits = 0;
    int race_frames = 0;
    int failures = 0;
    uint32_t prev_gen = race_map_generation();
    uint32_t now_ms = 1000;

    while (fgets(line, sizeof line, fp)) {
        size_t len = strlen(line);
        while (len && (line[len - 1] == '\n' || line[len - 1] == '\r')) line[--len] = '\0';
        if (!len) continue;

        if (strncmp(line, "MAP1|", 5) == 0) {
            map_chunks++;
            if (!race_map_accept(line, len)) {
                fprintf(stderr, "FAIL MAP1 rejected: %.80s...\n", line);
                failures++;
            } else {
                uint32_t g = race_map_generation();
                if (g != prev_gen) {
                    prev_gen = g;
                    map_commits++;
                    int tid = race_map_active_id();
                    int cnt = race_map_active_count();
                    int x0 = -1, y0 = -1, x5 = -1, y5 = -1;
                    race_map_xy(tid, 0.0, &x0, &y0);
                    race_map_xy(tid, 0.5, &x5, &y5);
                    if (!race_map_has(tid) || cnt != 256 ||
                        x0 < 0 || x0 > 1000 || y0 < 0 || y0 > 628 ||
                        x5 < 0 || x5 > 1000 || y5 < 0 || y5 > 628) {
                        fprintf(stderr, "FAIL MAP1 committed invalid state id=%d cnt=%d\n", tid, cnt);
                        failures++;
                    } else {
                        printf("C MAP COMMIT OK: id=%d pts=%d p0=(%d,%d) p50=(%d,%d)\n",
                               tid, cnt, x0, y0, x5, y5);
                    }
                }
            }
        } else {
            race_frames++;
            now_ms += 100;
            if (!race_feed_accept(&feed, line, len, now_ms)) {
                fprintf(stderr, "FAIL RACE4/5/6 rejected by firmware parser: %s\n", line);
                failures++;
            } else {
                race_frame_t out;
                race_feed_read(&feed, now_ms, 0.0, &out);
                if (!out.live || out.track_id <= 0) {
                    fprintf(stderr, "FAIL RACE4/5/6 invalid frame state track_id=%d\n", out.track_id);
                    failures++;
                }
            }
        }
    }
    fclose(fp);

    /* Verify MAP1 clear command */
    if (!race_map_accept("MAP1|0|0|0|", 11) || race_map_active_id() != 0) {
        fprintf(stderr, "FAIL MAP1 clear did not reset active map\n");
        failures++;
    }

    printf("C Protocol Verification Complete: map_chunks=%d, map_commits=%d, race_frames=%d, failures=%d\n",
           map_chunks, map_commits, race_frames, failures);
    return failures == 0 ? 0 : 1;
}
