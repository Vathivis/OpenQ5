#ifndef OPENQ5_NATIVE_GRID_ROUTE_H
#define OPENQ5_NATIVE_GRID_ROUTE_H

#include "path.h"
#if OPENQ5_REVISION >= 18
#include "homing.h"
#endif
#if OPENQ5_REVISION >= 22
#include "rings.h"
#endif

// Fixed test geometry, in 1/80 mm. The route contains only the horizontal
// legs. Home, approach, probe strokes and final lift have separate guards.
enum {
	Q5_GRID_PERIOD = 5000, Q5_GRID_CLEAR = 1880,
	Q5_GRID_LOW = 1440, Q5_GRID_HIGH = 1640
};
#if OPENQ5_REVISION >= 18
// Apply the same speed limit to the Cartesian move and each carriage.
enum { Q5_GRID_XY_MAX_US = 3500 };
int q5_grid_dda_begin(Q5DDA *dda, const Q5Segment *segment);
#endif

typedef struct {
#if OPENQ5_REVISION >= 22
	Q5Path leg[Q5_RINGS_COUNT+1];
	unsigned rings;
#else
	Q5Path leg[Q5_GRID_MAX*Q5_GRID_MAX+1];
#endif
	unsigned grid, rim, groups;
} Q5GridRoute;

// Run with the drives locked. The geometry and prepared route must stay
// unchanged until the return to center. A failed plan cannot be loaded.
int q5_grid_prepare(Q5GridRoute *r, const Q5Delta *d, unsigned grid, unsigned rim);
#if OPENQ5_REVISION >= 22
int q5_rings_prepare(Q5GridRoute *r, const Q5Delta *d);
#endif
int q5_grid_load(const Q5GridRoute *r, unsigned order, const Q5Line *expected, Q5Path *path);

#endif
