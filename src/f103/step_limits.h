#ifndef OPENQ5_STEP_LIMITS_H
#define OPENQ5_STEP_LIMITS_H

#include "state.h"

#define STEP_GEOMETRY Q5_U8(Q5_CONFIG + 4)
#define STEP_Z_HIT Q5_U32(Q5_MOTION + 0x168)

static inline int step_xy_pair(void) {
	return STEP_GEOMETRY == 1 || STEP_GEOMETRY == 2;
}

static inline int step_xz_pair(void) {
	return STEP_GEOMETRY == 8 || STEP_GEOMETRY == 9;
}

static inline int step_coupled(void) {
	return step_xy_pair() || step_xz_pair() || STEP_GEOMETRY == 10;
}

static inline int step_toward(unsigned directions, unsigned axis, int positive) {
	return (directions & (0x11u << axis)) == ((0x10u + positive) << axis);
}

static inline int step_contact(unsigned axis, int positive) {
	return Q5_ENDSTOP_ENABLED(axis + 3*positive) == 1 && (Q5_STABLE & (1u << (2*axis + positive)));
}

// Bits 4..6 enable the motors. Some geometries use two motors per axis.
static inline void stop_axis(uintptr_t move, unsigned axis) {
	unsigned mask = 0x10u << axis;
	if (axis < 2 && step_xy_pair())
		mask = 0x30;
	else if (axis != 1 && step_xz_pair())
		mask = 0x50;
	Q5_U32(move + 0x10) &= ~mask;
}

#endif
