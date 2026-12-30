#ifndef OPENQ5_NATIVE_ARC_H
#define OPENQ5_NATIVE_ARC_H

#include "delta.h"

// I and J are relative to the starting point. R selects the short arc
// when positive and the long arc when negative. Units are Q5_SCALE/mm.
typedef struct {
	int32_t i, j, r;
	unsigned clockwise;
} Q5ArcSpec;

typedef struct {
	int32_t i, j; // center minus start, in 1/256 of a tower step
	int32_t sweep; // signed millidegrees
	unsigned radius, length; // whole steps, rounded down and up respectively
} Q5Arc;

int q5_arc_setup(Q5Arc *a, const Q5Point *from, const Q5Point *to, const Q5ArcSpec *spec);
// Interpolate interior points only. The caller supplies the exact endpoints.
void q5_arc_point(const Q5Arc *a, const Q5Point *from, unsigned index, unsigned count, Q5Point *at);

#endif
