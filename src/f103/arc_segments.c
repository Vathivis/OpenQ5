#include "arc_segments.h"
#include "float_scale.h"
#include "numbers.h"
#include "numeric_arithmetic.h"
#include "sd_receiver_io.h"
#include "single.h"
#include "single_angles.h"
#include "single_runtime.h"
#include "state.h"
#include "thermal_periodic.h"
#include "travel.h"

static float sweep(float x, float y, float end_x, float end_y, int clockwise) {
	float dot = q5_float_add(q5_float_multiply(y, end_y), q5_float_multiply(x, end_x));
	float cross = q5_float_subtract(q5_float_multiply(x, end_y), q5_float_multiply(y, end_x));
	float angle = q5_atan2_single(cross, dot);
	// The clockwise negative-angle path actually performs both conversions.
	// Combining the two operations would lose a rounding step.
	const double turn = 0x1.921fb54442d18p+2;
	if (angle < (clockwise ? -0.000001f : bits_float(0x3727c5ad)))
		angle = q5_double_to_float(q5_double_add(q5_float_to_double(angle), turn));
	if (clockwise)
		angle = q5_double_to_float(q5_double_add(q5_float_to_double(angle), -turn));
	return angle;
}

static unsigned segment_count(float length) {
	float feed = Q5_F32(Q5_MOTION + 0x1ac);
	if (feed >= bits_float(0x42700001)) {
		float size = q5_float_multiply(feed, 0.01666f);
		if (size >= bits_float(0x40400001))
			size = 3.0f;
		length = q5_float_divide(length, size);
	}
	uint16_t count = q5_float_to_int(q5_floor_float(length));
	return count ? count : 1;
}

// 0x20634. Rotate the radius around the center in XY. Stock uses
// the unchanged sentinel for Z and feed, including the final move.
void q5_arc_segments(const float start[3], const float target[4], const float offset[2],
		float radius, int clockwise) {
	float x = -offset[0], y = -offset[1];
	float center_x = q5_float_add(start[0], offset[0]);
	float center_y = q5_float_add(start[1], offset[1]);
	int32_t steps = (int32_t)(Q5_DESTINATION(3) - (uint32_t)Q5_PLANNED(3));
	float extrusion = q5_float_multiply(q5_int_to_float(steps), Q5_MM_PER_STEP(3));
	float angle = sweep(x, y, q5_float_subtract(target[0], center_x),
		q5_float_subtract(target[1], center_y), clockwise);
	float length = q5_float_multiply(__builtin_fabsf(angle), radius);
	if (length < 0.001f)
		return;
	unsigned count = segment_count(length);
	float n = q5_uint_to_float(count);
	float step = q5_float_divide(angle, n);
	float e_step = q5_float_divide(extrusion, n);
	double theta = q5_float_to_double(step);
	double half_square = q5_double_multiply(q5_double_multiply(0.5, theta), theta);
	float cos_step = q5_double_to_float(q5_double_subtract(1.0, half_square));
	float e = q5_float_multiply(q5_int_to_float(Q5_PLANNED(3)), Q5_MM_PER_STEP(3));
	unsigned since_correction = 0;
	for (unsigned i = 1; i < count; ++i) {
		if (!(since_correction & 3)) {
			q5_receive_commands();
			q5_periodic_service();
		}
		if (since_correction < 25) {
			float next_y = q5_float_add(q5_float_multiply(cos_step, y), q5_float_multiply(step, x));
			x = q5_float_subtract(q5_float_multiply(cos_step, x), q5_float_multiply(step, y));
			y = next_y;
			++since_correction;
		} else {
			float rotation = q5_float_multiply(q5_uint_to_float(i), step);
			float cosine = q5_sine_phase_single(rotation, 1);
			float sine = q5_sine_phase_single(rotation, 0);
			x = q5_float_subtract(q5_float_multiply(offset[1], sine), q5_float_multiply(offset[0], cosine));
			y = q5_float_subtract(-q5_float_multiply(offset[0], sine), q5_float_multiply(offset[1], cosine));
			since_correction = 0;
		}
		e = q5_float_add(e_step, e);
		q5_move_to_real(q5_float_add(center_x, x), q5_float_add(center_y, y), Q5_UNCHANGED, e, Q5_UNCHANGED, 1);
	}
	q5_move_to_real(target[0], target[1], Q5_UNCHANGED, target[3], Q5_UNCHANGED, 1);
}
