#ifndef OPENQ5_NATIVE_BENCH_H
#define OPENQ5_NATIVE_BENCH_H

#include "firmware.h"
#include "path.h"

// These are fixed checks. No request accepts distances, duty, times,
// pin numbers or a G-code payload.
enum Q5Check {
	TIMER, LOWER, NOZZLE, BED, REFERENCE, CENTER, GRID, RINGS, BEDCHECK, HOTRINGS, FANCHECK, HOTEND, FEED, FEED10, CLEAN_NOZZLE
};

// Only exact command names can select one of these two distances.
#if OPENQ5_REVISION >= 29
static inline unsigned q5_feed_mm(enum Q5Check which) {
	return which == FEED10 ? 10 : which == FEED;
}
#else
#define q5_feed_mm(which) ((which) == FEED)
#endif

#ifdef OPENQ5_REFERENCE
int q5_bench_pin(unsigned port, unsigned pin, unsigned high);
int q5_bench_pins(int moving);
#if OPENQ5_REVISION >= 18
unsigned q5_bench_elapsed(unsigned start);
void q5_bench_delay_us(unsigned us);
int q5_bench_can_step(void);
enum Q5FastGroup { Q5_OTHER, Q5_FIRST_HOME, Q5_LEVELING };
void q5_bench_did_step(enum Q5FastGroup group);
void q5_bench_report_time(void);
#endif
#endif
int q5_open_inputs(void);
int q5_cold(const Q5State *app);
int q5_bench_panel(void);
#if OPENQ5_REVISION >= 24
enum Q5PanelTouch {
	Q5_PANEL_FAULT = -2, Q5_PANEL_CANCEL = -1, Q5_PANEL_CLEAR, Q5_PANEL_HOLD, Q5_PANEL_OTHER
};
#endif
int q5_bench_touch(const DiagReadings *r);
void q5_bench_screen(enum Q5Check which);
void q5_bench_prompt(int release);
void q5_bench_running(void);
#if OPENQ5_REVISION >= 28
void q5_bench_temperatures(int tool, int bed);
int q5_bench_display_fast(void);
void q5_bench_live(unsigned at, int tool, int bed, const char *phase);
#endif
void q5_bench_exit(void);
void q5_bench_check(Q5State *app, int path);
void q5_bench_request(Q5State *app, enum Q5Check which);
void q5_reset_report(void);
#if OPENQ5_REVISION >= 8
void q5_bench_sense(Q5State *app);
#endif

#endif
