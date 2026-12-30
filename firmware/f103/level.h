#ifndef OPENQ5_NATIVE_LEVEL_H
#define OPENQ5_NATIVE_LEVEL_H

#include "path.h"

// Native G33 survey. The consumer must already have referenced the
// towers and checked the detachable probe. This code never reads pins.
enum Q5LevelPhase {
	Q5_LEVEL_IDLE, Q5_LEVEL_CENTER, Q5_LEVEL_TRAVEL, Q5_LEVEL_DOWN, Q5_LEVEL_UP,
	Q5_LEVEL_RETURN, Q5_LEVEL_SETTLE, Q5_LEVEL_COMPLETE, Q5_LEVEL_ERROR
};

enum Q5LevelFault {
	Q5_LEVEL_OK, Q5_LEVEL_SETTINGS, Q5_LEVEL_PATH, Q5_LEVEL_INPUTS,
	Q5_LEVEL_EARLY, Q5_LEVEL_MISS, Q5_LEVEL_BOUNCE, Q5_LEVEL_STUCK,
	Q5_LEVEL_STOP, Q5_LEVEL_DEADLINE, Q5_LEVEL_RECORD
};

typedef struct {
	unsigned phase, fault, delay_us, step, positive, count;
	Q5Point position;
	Q5Node node;
	int32_t nominal, sample;
	unsigned age, same;
	Q5Survey *survey;
	const Q5Delta *geometry;
	Q5Path path;
	Q5DDA dda;
	unsigned pending;
} Q5Level;

int q5_level_begin(Q5Level *l, Q5Survey *survey, const Q5Delta *d, const Q5Machine *m,
	const Q5Point *known, unsigned grid, unsigned rim);
// Supply X/Y/Z inputs in bits 0..2, probe in bit 3. Other bits cancel.
// A successful tick supplies one mask and the wait until the next sample.
int q5_level_tick(Q5Level *l, unsigned inputs, unsigned elapsed_us);
void q5_level_abort(Q5Level *l);

#endif
