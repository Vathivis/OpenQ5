#ifndef OPENQ5_NATIVE_BENCH_CLOCK_H
#define OPENQ5_NATIVE_BENCH_CLOCK_H
#include "homing.h"

// SysTick keeps its AHB / 8 source and 24-bit reload across the switch.
enum {
	Q5_COUNTER_MASK = 0xffffff, Q5_FAST_TICKS = 8,
	Q5_FAST_STEP_US = Q5_FAST_PERIOD_US, Q5_FAST_SCAN_US = 525
};

int q5_bench_fast_clock(void);
int q5_bench_clock_ready(void);

#endif
