#ifndef OPENQ5_NATIVE_CENTER_H
#define OPENQ5_NATIVE_CENTER_H

#include "homing.h"

// One fixed, uncompensated center measurement. Only the board driver
// records a step, after sending its pulse to all three towers.
enum Q5CenterPhase { Q5_CENTER_IDLE, Q5_CENTER_DOWN, Q5_CENTER_UP, Q5_CENTER_DONE };

typedef struct {
	unsigned valid, requested, phase;
	unsigned down, up, z;
	unsigned latched, age, same;
} Q5Center;

void q5_center_setup(Q5Center *c, const Q5Delta *d, const Q5Machine *m);
const char *q5_center_start(Q5Center *c, const Q5Point *from);
const char *q5_center_poll(Q5Center *c, unsigned inputs);
const char *q5_center_tick(Q5Center *c, unsigned inputs, unsigned *step);

#endif
