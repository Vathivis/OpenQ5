#ifndef OPENQ5_NATIVE_DELTA_H
#define OPENQ5_NATIVE_DELTA_H

#include "machine_profile.h"
#include "survey.h"

// Cartesian coordinates, carriage heights and trims are in 1/80 mm.
// A tower height is relative to the carriage datum, not a switch reading.
typedef struct {
	int32_t x, y, z;
} Q5Point;

typedef struct {
	int32_t x[3], y[3], rod_squared[3], ceiling[3], trim[3];
	int32_t radius, height;
} Q5Delta;

// Check a Cartesian point before applying the grid. Tower limits
// apply to the corrected physical position in q5_delta_at().
static inline int q5_delta_bounds(const Q5Delta *d, const Q5Point *p) {
	return d->height && p->z >= 0 && p->z <= d->height &&
		p->x >= -d->radius && p->x <= d->radius &&
		p->y >= -d->radius && p->y <= d->radius &&
		p->x*p->x+p->y*p->y <= d->radius*d->radius;
}

int q5_delta_setup(Q5Delta *d, const Q5Machine *m);
int q5_delta_at(const Q5Delta *d, const Q5Point *p, int32_t tower[3]);
unsigned q5_isqrt(unsigned square);
#ifdef OPENQ5_ARCS
int q5_sin_q28(int angle);
#endif

#endif
