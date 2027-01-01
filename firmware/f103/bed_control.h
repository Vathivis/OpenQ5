#ifndef OPENQ5_BED_CONTROL_H
#define OPENQ5_BED_CONTROL_H

#include "temperature.h"

// A single guarded bench run. There is no user-selectable duty or target.
// Units are 0.1 C and milliseconds, except for the SysTick input.
enum Q5BedStage { Q5_BED_OFF, Q5_BED_WARM, Q5_BED_RUN, Q5_BED_COMPLETE, Q5_BED_FAULT };
enum { Q5_BED_SOAK_MS = 180000, Q5_BED_WARM_LIMIT = 900000, Q5_BED_TARGET = 650 };

typedef struct {
	Q5Thermal loop;
	enum Q5BedStage stage;
	unsigned check, on, ticks, fraction, ms, fired, continuous, stable, start;
	unsigned windows, tool_sum, bed_sum, count, sum, gap;
	int cold_tool, cold_bed, tool, bed, peak, low, high;
} Q5Bed;

const char *q5_bed_begin(Q5Bed *b, unsigned ticks, int tool, int bed, int check);
const char *q5_bed_update(Q5Bed *b, unsigned ticks, int tool, int bed);

#endif
