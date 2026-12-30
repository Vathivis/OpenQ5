#ifndef OPENQ5_NATIVE_OVERRIDE_H
#define OPENQ5_NATIVE_OVERRIDE_H

#include "travel.h"

// Keep the programmed feed and logical E independent of the effective
// event rate and the number of pulses actually sent to the extruder.
typedef struct {
	unsigned speed, flow, programmed;
	int remainder; // Signed hundredths of an E step.
} Q5Override;

int q5_override_set(Q5Override *o, const Q5GCode *cmd);
// Apply once, after travel validation and before q5_feed_begin. A failed
// motion discards the job. At the end of a line restore programmed feed.
enum Q5Plan q5_override_line(Q5Override *o, Q5Travel *travel);

#endif
