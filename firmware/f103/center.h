#ifndef OPENQ5_NATIVE_CENTER_H
#define OPENQ5_NATIVE_CENTER_H

#include "homing.h"

// One uncompensated measurement. Only the board driver
// records a step, after sending its pulse to all three towers.
enum Q5CenterPhase { Q5_CENTER_IDLE, Q5_CENTER_DOWN, Q5_CENTER_UP, Q5_CENTER_DONE };

typedef struct {
	unsigned valid, requested, phase;
	unsigned down, up, z;
	unsigned latched, age, same;
#if OPENQ5_REVISION >= 17
	unsigned origin, first, repeat;
#endif
} Q5Center;

#if OPENQ5_REVISION >= 17
enum {
#if OPENQ5_REVISION >= 18
	Q5_PROBE_FAST_US = Q5_FAST_PERIOD_US,
#else
	Q5_PROBE_FAST_US = 4000,
#endif
	Q5_PROBE_SLOW_US = 12000,
	Q5_PROBE_BACK = 2*Q5_UNITS, Q5_PROBE_TOLERANCE = Q5_UNITS/4,
	Q5_PROBE_LOW = 18*Q5_UNITS, Q5_PROBE_HIGH = 20*Q5_UNITS+Q5_UNITS/2
};

enum Q5ProbeFault {
	Q5_PROBE_OK, Q5_PROBE_STATE, Q5_PROBE_SWITCH, Q5_PROBE_EARLY,
	Q5_PROBE_MISS, Q5_PROBE_BOUNCE, Q5_PROBE_STUCK, Q5_PROBE_RECONTACT,
	Q5_PROBE_DISAGREE
};

// The center check and each point of the physical grid use the same
// stroke. The first contact is a reference for the slower approach.
typedef Q5Center Q5ProbeStroke;

void q5_probe_begin(Q5ProbeStroke *s, unsigned origin);
unsigned q5_probe_period(const Q5ProbeStroke *s);
enum Q5ProbeFault q5_probe_poll(Q5ProbeStroke *s, unsigned inputs);
enum Q5ProbeFault q5_probe_tick(Q5ProbeStroke *s, unsigned inputs, unsigned *step);
#endif

void q5_center_setup(Q5Center *c, const Q5Delta *d, const Q5Machine *m);
const char *q5_center_start(Q5Center *c, const Q5Point *from);
const char *q5_center_poll(Q5Center *c, unsigned inputs);
const char *q5_center_tick(Q5Center *c, unsigned inputs, unsigned *step);

#endif
