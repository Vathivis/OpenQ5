#include "arc_move.h"
#include "arc_length.h"
#include "arc_segments.h"
#include "float_scale.h"
#include "linear_move.h"
#include "numbers.h"
#include "numeric_arithmetic.h"
#include "report.h"
#include "single.h"
#include "state.h"

static float millimeters(float value, int inches) {
	return inches ? q5_double_to_float(q5_double_multiply(q5_float_to_double(value), 25.4)) : value;
}

// R specifies a circle through both endpoints. Stock computes 4*r*r in
// single precision before using double precision for the chord and center.
static int from_radius(const float start[3], const float target[4], float offset[2],
		float *radius, unsigned g) {
	double dx = q5_float_to_double(q5_float_subtract(target[0], start[0]));
	double dy = q5_float_to_double(q5_float_subtract(target[1], start[1]));
	float diameter_sq = q5_float_multiply(q5_float_multiply(4.0f, *radius), *radius);
	double height_sq = q5_double_subtract(q5_float_to_double(diameter_sq), q5_double_multiply(dx, dx));
	height_sq = q5_double_subtract(height_sq, q5_double_multiply(dy, dy));
	double height = q5_sqrt_double(height_sq);
	double factor = -q5_double_divide(height, q5_hypot_double(dx, dy));
	if (q5_double_class(factor) == Q5_NAN) {
		q5_error_line("Invalid arc");
		return 0;
	}
	if (g == 3)
		factor = -factor;
	if (*radius < 0) {
		factor = -factor;
		*radius = -*radius;
	}
	double cx = q5_double_subtract(dx, q5_double_multiply(dy, factor));
	double cy = q5_double_add(q5_double_multiply(dx, factor), dy);
	offset[0] = q5_double_to_float(q5_double_multiply(cx, 0.5));
	offset[1] = q5_double_to_float(q5_double_multiply(cy, 0.5));
	return 1;
}

// 0x110ee. G2 and G3 share the normal position and extrusion checks.
void q5_arc_move(Q5Command *command) {
	float start[3] = {Q5_CURRENT(0), Q5_CURRENT(1), Q5_CURRENT(2)};
	if (!q5_linear_move(command))
		return;

	unsigned fields = command->extra;
	int inches = Q5_U8(Q5_MOTION + 0x108);
	float offset[2] = {
		millimeters(fields & 1 ? command->i : 0, inches),
		millimeters(fields & 2 ? command->j : 0, inches)
	};
	float target[4] = {Q5_CURRENT(0), Q5_CURRENT(1), Q5_CURRENT(2),
		q5_float_multiply(q5_int_to_float((int32_t)Q5_DESTINATION(3)), Q5_MM_PER_STEP(3))};

	float radius;
	if (fields & 4) {
		radius = millimeters(command->r, inches);
		if (!from_radius(start, target, offset, &radius, command->g))
			return;
	} else {
		radius = q5_hypot_single(offset[0], offset[1]);
	}
	q5_arc_segments(start, target, offset, radius, command->g == 2);
}
