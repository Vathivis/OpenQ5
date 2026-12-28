#include "g32.h"
#include "correction.h"
#include "limits.h"
#include "numbers.h"
#include "numeric_arithmetic.h"
#include "probe.h"
#include "report.h"
#include "single.h"
#include "single_runtime.h"
#include "state.h"
#include "thermal_periodic.h"
#include "thermal_targets_io.h"
#include "travel.h"

#define LEFT Q5_I32(Q5_MOTION + 0x168)
#define TOWER(i) Q5_U32(Q5_MOTION + 0xc8 + 4*(i))
#define CONTACT_Z Q5_U32(Q5_MOTION + 0x104)
#define DELTA Q5_U8(Q5_DERIVED + 0x7e)
#define CORRECTION Q5_U8(Q5_MOTION + 0x28)
#define POINT Q5_U8(0x2000cda9)
#define GRID_SIZE Q5_F32(Q5_CONFIG + 0xe8)
#define OFFSET(i) Q5_F32(Q5_MIRROR + 0x320 + 4*(i))
#define X(i) Q5_F32(Q5_MIRROR + 0x330 + 8*(i))
#define Y(i) Q5_F32(Q5_MIRROR + 0x334 + 8*(i))

typedef struct {
	float xx, xy, yy, x, y, xz, yz, z, count;
} PlaneSums;

static float add(float a, float b) {
	return q5_float_add(a, b);
}

static float sub(float a, float b) {
	return q5_float_subtract(a, b);
}

static float mul(float a, float b) {
	return q5_float_multiply(a, b);
}

static int fail(const char *text) {
	q5_error_line(text);
	return 0;
}

static int triggered(void) {
	return Q5_PROBE_ENABLED == 1 && (Q5_STABLE & 128);
}

static void vertical(uint32_t steps) {
	q5_probe_move(0, 0, (int32_t)steps, 0, Q5_F32(Q5_MIRROR + 0x32c), 1, 1, 1);
}

static int32_t axis(unsigned i) {
	float step = mul(Q5_STEPS_PER_MM(i), OFFSET(i));
	return q5_float_to_int(add(step, q5_int_to_float(Q5_PLANNED(i))));
}

static void save_point(float z) {
	if (Q5_U8(0x2000cda8) != 1)
		return;
	Q5_F32(0x2000cd94 + 4*POINT) = z;
	++POINT;
	Q5_U8(0x2000cdab) = 1;
	if (POINT == 4) {
		POINT = 0;
		Q5_U8(0x2000cdaa) = 1;
	}
}

// Stock inlines one contact eight times. Unlike the multi-sample probe,
// this path does not divide the measured distance by the sample count.
static int contact(float x, float y, float *result) {
	q5_move_to(x, y, Q5_UNCHANGED, Q5_UNCHANGED, Q5_F32(Q5_MIRROR + 0x348));
	q5_wait_motion();
	uint32_t start = (uint32_t)Q5_PLANNED(2);
	if (DELTA == 1)
		CONTACT_Z = TOWER(2);
	q5_sample_endstops();
	q5_sample_endstops();
	if (triggered())
		return fail("z-probe triggered before starting probing.");
	LEFT = -1;
	Q5_MOTION_FLAGS |= 0x40;
	vertical(2u * (Q5_MIN_STEPS(2) - Q5_MAX_STEPS(2)));
	if (LEFT < 0)
		return fail("Z-probe failed");
	Q5_MOTION_FLAGS &= 0xbf;
	if (DELTA == 1)
		LEFT = (int32_t)(CONTACT_Z - TOWER(2));
	uint32_t left = (uint32_t)LEFT;
	if (Q5_U8(Q5_CONFIG + 4) == 3)
		for (unsigned i = 0; i < 3; ++i)
			TOWER(i) += left;
	Q5_PLANNED(2) = (int32_t)((uint32_t)Q5_PLANNED(2) + left);
	float steps = q5_int_to_float((int32_t)(start - (uint32_t)Q5_PLANNED(2)));
	float z = add(mul(steps, Q5_MM_PER_STEP(2)), OFFSET(2));
	float adjustment = 0;
	if (CORRECTION) {
		int32_t delta = q5_z_correction((const Q5Correction *)Q5_MOTION, axis(0), axis(1), 0);
		adjustment = mul(q5_int_to_float(delta), Q5_MM_PER_STEP(2));
		z = add(z, adjustment);
	}
	z = add(q5_probe_result(Q5_CURRENT(0), Q5_CURRENT(1)), z);
	q5_report_prefix("Z-probe:", z, 2);
	q5_report_prefix(" X:", Q5_CURRENT(0), 2);
	if (CORRECTION) {
		q5_report_prefix(" Y:", Q5_CURRENT(1), 2);
		q5_report_suffix(" zCorr:", adjustment, 2);
	} else {
		q5_report_suffix(" Y:", Q5_CURRENT(1), 2);
	}
	vertical(start - (uint32_t)Q5_PLANNED(2));
	if (triggered())
		return fail("z-probe did not untrigger after going back to start position.");
	save_point(z);
	*result = z;
	return !q5_float_equal(z, -888);
}

static void accumulate(PlaneSums *s, float x, float y, float z) {
	s->count = add(s->count, 1);
	s->xx = add(mul(x, x), s->xx);
	s->xy = add(mul(x, y), s->xy);
	s->yy = add(mul(y, y), s->yy);
	s->x = add(s->x, x);
	s->y = add(s->y, y);
	s->xz = add(mul(x, z), s->xz);
	s->yz = add(mul(y, z), s->yz);
	s->z = add(s->z, z);
}

static int grid(PlaneSums *s) {
	float scale = q5_float_divide(1, add(-1, GRID_SIZE));
	float x0 = X(0), y0 = Y(0);
	float dx = mul(sub(X(1), x0), scale), dy = mul(sub(Y(1), y0), scale);
	float ex = mul(sub(X(2), x0), scale), ey = mul(sub(Y(2), y0), scale);
	for (int32_t row = 0; q5_int_to_float(row) < GRID_SIZE; ++row) {
		float rx = add(mul(dx, q5_int_to_float(row)), x0);
		float ry = add(mul(dy, q5_int_to_float(row)), y0);
		for (int32_t col = 0; q5_int_to_float(col) < GRID_SIZE; ++col) {
			float x = add(rx, mul(ex, q5_int_to_float(col)));
			float y = add(ry, mul(ey, q5_int_to_float(col)));
			float z;
			if (!contact(x, y, &z))
				return 0;
			accumulate(s, x, y, z);
		}
	}
	return 1;
}

static float reflection(float a, float b, float direction, float t) {
	float distance = sub(add(mul(t, direction), b), a);
	double twice = q5_double_multiply(q5_float_to_double(distance), 2);
	return q5_double_to_float(q5_double_add(twice, q5_float_to_double(a)));
}

// Reflect point 0 about the line through points 1 and 2. Use the extra
// reading to adjust the height at the first point before fitting the plane.
static int four_points(PlaneSums *s) {
	float dx = sub(X(2), X(1)), dy = sub(Y(2), Y(1));
	float dot = add(mul(sub(Y(0), Y(1)), dy), mul(sub(X(0), X(1)), dx));
	float t = q5_float_divide(dot, add(mul(dy, dy), mul(dx, dx)));
	float x3 = reflection(X(0), X(1), dx, t), y3 = reflection(Y(0), Y(1), dy, t);
	float z[4];
	for (unsigned i = 0; i < 3; ++i)
		if (!contact(X(i), Y(i), &z[i]))
			return 0;
	if (!contact(x3, y3, &z[3]))
		return 0;
	float projected = add(mul(sub(z[2], z[1]), t), z[1]);
	double half = q5_double_multiply(q5_float_to_double(sub(z[3], z[0])), 0.5);
	z[0] = q5_double_to_float(q5_double_subtract(q5_float_to_double(projected), half));
	// In this method the accumulated products are the left operands.
	for (unsigned i = 0; i < 3; ++i) {
		float x = X(i), y = Y(i);
		s->xx = add(s->xx, mul(x, x));
		s->xy = add(s->xy, mul(x, y));
		s->yy = add(s->yy, mul(y, y));
		s->x = add(s->x, x);
		s->y = add(s->y, y);
		s->xz = add(s->xz, mul(z[i], x));
		s->yz = add(s->yz, mul(z[i], y));
		s->z = add(s->z, z[i]);
	}
	s->count = 3;
	return 1;
}

// Solve the normal equations for z = ax + by + c. The original code
// uses the stock division result even when the determinant is zero.
static void solve(const PlaneSums *s, float plane[3]) {
	float b = sub(mul(s->x, s->y), mul(s->xy, s->count));
	float a = sub(mul(s->yy, s->count), mul(s->y, s->y));
	float c = sub(mul(s->xy, s->y), mul(s->yy, s->x));
	float det = add(mul(s->xy, b), add(mul(s->xx, a), mul(c, s->x)));
	float dx = add(mul(s->xz, a), add(mul(s->yz, b), mul(s->z, c)));
	plane[0] = q5_float_divide(dx, det);
	float e = sub(mul(s->xy, s->x), mul(s->xx, s->y));
	float d = sub(mul(s->xx, s->count), mul(s->x, s->x));
	float dy = add(mul(s->xz, b), add(mul(d, s->yz), mul(s->z, e)));
	plane[1] = q5_float_divide(dy, det);
	float f = sub(mul(s->yy, s->xx), mul(s->xy, s->xy));
	float bias = add(mul(s->xz, c), add(mul(s->yz, e), mul(f, s->z)));
	plane[2] = q5_float_divide(bias, det);
	q5_report_prefix("plane: a = ", plane[0], 4);
	q5_report_prefix(" b = ", plane[1], 4);
	q5_report_suffix(" c = ", plane[2], 4);
}

// 0x31b94
int q5_probe_plane(float plane[3]) {
	PlaneSums sums = {0};
	switch (Q5_U8(Q5_CONFIG + 0xbd)) {
	case 0:
		for (unsigned i = 0; i < 3; ++i) {
			float z;
			if (!contact(X(i), Y(i), &z))
				return 0;
			accumulate(&sums, X(i), Y(i), z);
		}
		break;
	case 1:
		if (!grid(&sums))
			return 0;
		break;
	case 2:
		if (!four_points(&sums))
			return 0;
		break;
	default:
		q5_output("#error Unknown bed leveling method");
		break;
	}
	solve(&sums, plane);
	return 1;
}
