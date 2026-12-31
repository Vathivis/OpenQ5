#ifndef OPENQ5_NATIVE_BENCH_H
#define OPENQ5_NATIVE_BENCH_H

#include "firmware.h"
#include "path.h"

// These are fixed checks. No request accepts distances, duty, times,
// pin numbers or a G-code payload.
enum Q5Check { TIMER, LOWER, NOZZLE, BED, REFERENCE, CENTER, GRID };

#ifdef OPENQ5_REFERENCE
int q5_bench_pin(unsigned port, unsigned pin, unsigned high);
int q5_bench_pins(int moving);
#endif
int q5_open_inputs(void);
int q5_cold(const Q5State *app);
int q5_bench_panel(void);
int q5_bench_touch(const DiagReadings *r);
void q5_bench_screen(enum Q5Check which);
void q5_bench_prompt(int release);
void q5_bench_running(void);
void q5_bench_exit(void);
void q5_bench_check(Q5State *app, int path);
void q5_bench_request(Q5State *app, enum Q5Check which);
void q5_reset_report(void);
#if OPENQ5_REVISION >= 8
void q5_bench_sense(Q5State *app);
#endif

#endif
