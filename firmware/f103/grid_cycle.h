#ifndef OPENQ5_NATIVE_GRID_CYCLE_H
#define OPENQ5_NATIVE_GRID_CYCLE_H

#include "level.h"

// A private, cold measurement. The draft never supplies compensation
// and is not visible to the simulator, settings or file commands.
enum Q5GridStage {
	Q5_GRID_IDLE, Q5_GRID_APPROACH, Q5_GRID_MEASURE, Q5_GRID_LIFT, Q5_GRID_PARKED
};

#if OPENQ5_REVISION >= 17
enum { Q5_GRID_SIZE = 10, Q5_GRID_XY = 149898, Q5_GRID_BUDGET_US = 1920000000 };
#else
enum { Q5_GRID_SIZE = 5, Q5_GRID_XY = 84623, Q5_GRID_BUDGET_US = 960000000 };
#endif

enum { Q5_GRID_TOP = 16682, Q5_GRID_STROKE = Q5_GRID_TOP-Q5_GRID_CLEAR };

typedef struct {
	Q5GridRoute route;
	Q5Survey draft;
	Q5Level level;
	unsigned requested, stage, prior;
	unsigned mask, positive, approach, xy, down, up, lift;
	int32_t tower[3];
#if OPENQ5_REVISION >= 22
	uint16_t ring_height[Q5_RINGS_COUNT];
#endif
} Q5GridCycle;

#if OPENQ5_REVISION >= 17
unsigned q5_grid_period(const Q5GridCycle *g);
#endif
#if OPENQ5_REVISION >= 19
int q5_grid_home(Q5Home *h, const Q5Delta *d, const Q5Machine *m);
#endif
void q5_grid_reset(Q5GridCycle *g);
int q5_grid_arm(Q5GridCycle *g, const Q5Delta *d, const Q5Machine *m);
#if OPENQ5_REVISION >= 22
int q5_rings_arm(Q5GridCycle *g, const Q5Delta *d, const Q5Machine *m);
// After q5_grid_complete, return the absolute contact height. Zero
// means the index or completed ring survey is unavailable.
int q5_rings_height(const Q5GridCycle *g, unsigned index);
#endif
const char *q5_grid_start(Q5GridCycle *g, const Q5Point *from, const int32_t tower[3]);
const char *q5_grid_poll(Q5GridCycle *g, unsigned inputs);
const char *q5_grid_tick(Q5GridCycle *g, unsigned inputs, unsigned elapsed_us);
// Recheck at the pins and account for a group only after both ports
// returned low. Any error ends the entire run without publishing a map.
const char *q5_grid_recheck(Q5GridCycle *g, unsigned inputs);
const char *q5_grid_sent(Q5GridCycle *g);
int q5_grid_complete(const Q5GridCycle *g);

#endif
