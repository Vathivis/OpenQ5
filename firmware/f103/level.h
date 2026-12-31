#ifndef OPENQ5_NATIVE_LEVEL_H
#define OPENQ5_NATIVE_LEVEL_H

#include "path.h"
#if OPENQ5_REVISION >= 16
#include "grid_route.h"
#if OPENQ5_REVISION >= 17
#include "center.h"
#endif
#endif

// Native G33 survey. The consumer must already have referenced the
// towers and checked the detachable probe. This code never reads pins.
enum Q5LevelPhase {
	Q5_LEVEL_IDLE, Q5_LEVEL_CENTER, Q5_LEVEL_TRAVEL, Q5_LEVEL_DOWN, Q5_LEVEL_UP,
	Q5_LEVEL_RETURN, Q5_LEVEL_SETTLE, Q5_LEVEL_COMPLETE, Q5_LEVEL_ERROR
};

enum Q5LevelFault {
	Q5_LEVEL_OK, Q5_LEVEL_SETTINGS, Q5_LEVEL_PATH, Q5_LEVEL_INPUTS,
	Q5_LEVEL_EARLY, Q5_LEVEL_MISS, Q5_LEVEL_BOUNCE, Q5_LEVEL_STUCK,
	Q5_LEVEL_STOP, Q5_LEVEL_DEADLINE, Q5_LEVEL_RECORD, Q5_LEVEL_REPEAT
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
#if OPENQ5_REVISION >= 16
	const Q5GridRoute *route;
	unsigned hold;
#endif
#if OPENQ5_REVISION >= 17
	Q5ProbeStroke stroke;
#endif
#if OPENQ5_REVISION >= 22
	uint16_t *ring_height;
#endif
} Q5Level;

int q5_level_begin(Q5Level *l, Q5Survey *survey, const Q5Delta *d, const Q5Machine *m,
	const Q5Point *known, unsigned grid, unsigned rim);
#if OPENQ5_REVISION >= 16
// The board supplies a validated, immutable XY route and a measured
// start at clearance. Use a private survey until the board parks.
int q5_level_begin_prepared(Q5Level *l, Q5Survey *survey, const Q5Delta *d, const Q5Machine *m,
		const Q5Point *known, const Q5GridRoute *route);
#if OPENQ5_REVISION >= 22
int q5_level_begin_rings(Q5Level *l, const Q5Delta *d, const Q5Machine *m, const Q5Point *known,
		const Q5GridRoute *route, uint16_t height[Q5_RINGS_COUNT]);
#endif
int q5_level_poll(Q5Level *l, unsigned inputs);
// For a nonzero proposed mask, supply a fresh pin reading before the
// pulse. A suppressed group returns success with l->step cleared.
int q5_level_recheck(Q5Level *l, unsigned prior_phase, unsigned inputs);
#endif
// Supply X/Y/Z inputs in bits 0..2, probe in bit 3. Other bits cancel.
// A successful tick supplies one mask and the wait until the next sample.
int q5_level_tick(Q5Level *l, unsigned inputs, unsigned elapsed_us);
void q5_level_abort(Q5Level *l);
#if OPENQ5_REVISION >= 17
int q5_level_probe_sent(Q5Level *l, unsigned phase);
#endif

#endif
