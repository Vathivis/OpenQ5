#ifndef OPENQ5_HOTEND_CONTROL_H
#define OPENQ5_HOTEND_CONTROL_H

#include "temperature.h"

// Fixed stationary checks. Temperatures are tenths of a degree C.
// FAN and the heating sequence are separate, single-use requests.
#if OPENQ5_REVISION >= 28
// Bed power stays off. A warm bed may still be cooling from a survey.
static inline int q5_nozzle_inputs(int tool, int bed) {
	return tool >= 50 && tool < 2250 && bed >= 50 && bed < 700;
}
#endif

enum Q5HotendStage {
	Q5_NOZ_IDLE, Q5_NOZ_FAN, Q5_NOZ_LOW, Q5_NOZ_HIGH, Q5_NOZ_HOLD,
	Q5_NOZ_COOL, Q5_NOZ_DONE, Q5_NOZ_FAULT
};

typedef struct {
	Q5Thermal loop;
	enum Q5HotendStage stage;
	const char *error;
	unsigned ticks, fraction, ms, gap, windows, tool_sum, bed_sum;
	unsigned on, fan, fired, blown, stable, hold, off, count, sum;
	int base, cold_bed, tool, bed, peak, low, high, at_off;
#if OPENQ5_REVISION >= 27
	unsigned feeding;
#endif
#if OPENQ5_REVISION >= 28
	int start_min;
#endif
} Q5Hotend;

void q5_hotend_start(Q5Hotend *h, unsigned fan, unsigned counter);
// A fresh window contains 16 DMA pairs. A missing window is a fault.
// Return 0 on fault, 1 while running or 2 after verified shutdown.
int q5_hotend_tick(Q5Hotend *h, unsigned counter, unsigned fresh, int tool, int bed);

#endif
