#include "g32.h"
#include "config.h"
#include "correction.h"
#include "kinematics.h"
#include "numbers.h"
#include "position.h"
#include "probe.h"
#include "report.h"
#include "sd_homing.h"
#include "single.h"
#include "single_runtime.h"
#include "state.h"
#include "travel.h"

#define FEED Q5_F32(Q5_MOTION + 0x1ac)
#define HEIGHT Q5_F32(Q5_MOTION + 0x1a4)
#define R(i) Q5_F32(Q5_ROTATION + 4*(i))

static float add(float a, float b) {
	return q5_float_add(a, b);
}

static float sub(float a, float b) {
	return q5_float_subtract(a, b);
}

static float mul(float a, float b) {
	return q5_float_multiply(a, b);
}

static float square(float x) {
	return mul(x, x);
}

static void normalize(unsigned first, float length) {
	for (unsigned i = first; i < first + 3; ++i)
		R(i) = q5_float_divide(R(i), length);
}

// Sample the fitted plane at the origin and at the two unit offsets.
// Subtracting these heights preserves the rounding of large Z offsets.
static void rotation(const float plane[3]) {
	float a = plane[0], b = plane[1], c = plane[2];
	float ax = mul(a, 0), by = mul(b, 0);
	float origin = add(add(ax, by), c);
	float x = sub(origin, add(add(a, by), c));
	float y = sub(origin, add(add(b, ax), c));
	R(6) = -x;
	R(7) = -y;
	R(8) = 1;
	normalize(6, q5_sqrt_single(add(add(square(y), square(x)), 1)));
	R(0) = 1;
	R(1) = 0;
	R(2) = -q5_float_divide(R(6), R(8));
	normalize(0, q5_sqrt_single(add(square(R(2)), 1)));
	// Cross the normal with the first row to obtain the remaining axis.
	R(3) = sub(mul(R(7), R(2)), mul(R(8), R(1)));
	R(4) = sub(mul(R(0), R(8)), mul(R(6), R(2)));
	R(5) = sub(mul(R(6), R(1)), mul(R(0), R(7)));
	normalize(3, q5_sqrt_single(add(square(R(5)), add(square(R(4)), square(R(3))))));
	q5_report_array("Transformation matrix:", (const float *)Q5_ROTATION, 9, 6);
}

static float height_at_tool(const float plane[3]) {
	float x = mul(q5_int_to_float(Q5_PLANNED(0)), Q5_MM_PER_STEP(0));
	float y = mul(q5_int_to_float(Q5_PLANNED(1)), Q5_MM_PER_STEP(1));
	float z = add(add(mul(y, plane[1]), mul(x, plane[0])), plane[2]);
	q5_report_prefix("CurrentZ:", z, 2);
	q5_report_suffix(" atZ:", Q5_CURRENT(2), 2);
	return z;
}

static void adjust_height(float z, int32_t option) {
	Q5_F32(Q5_MOTION + 0x1a8) = 0;
	if (Q5_ENDSTOP_ENABLED(5) != 1)
		return;
	float current = Q5_CURRENT(2);
	if (Q5_MOTION_FLAGS & 32) {
		float xy = add(mul(R(7), Q5_CURRENT(1)), mul(R(6), Q5_CURRENT(0)));
		current = add(mul(R(8), current), xy);
	}
	q5_report_suffix("Z after rotation:", current, 2);
	if (option != 0) {
		HEIGHT = add(sub(z, current), HEIGHT);
		q5_report_suffix("Printer height:", HEIGHT, 2);
	}
}

// 0x33904. The missing S option is -1. It allows a height adjustment
// but does not request the nonvolatile save at S >= 2.
int q5_g32_level(Q5Command *command) {
	float feed = FEED;
	int32_t option = command->fields & 0x400 ? command->s : -1;
	Q5Correction *grid = (Q5Correction *)Q5_MOTION;
	uint8_t correction = grid->enabled;
	q5_correction_disable(grid, 0);
	q5_set_autolevel(0);
	q5_reset_rotation(1);
	if (Q5_U8(Q5_CONFIG + 4) == 3) {
		q5_home_axes(1, 1, 1);
		float lift = add(5, Q5_F32(Q5_MIRROR + 0x328));
		q5_move_to(Q5_UNCHANGED, Q5_UNCHANGED, lift, Q5_UNCHANGED, Q5_F32(Q5_MOTION + 0xc4));
	}
	q5_probe_start(1);
	q5_set_g92_offsets(0, 0, 0);
	float plane[3];
	if (!q5_probe_plane(plane)) {
		// Stock returns before restoring the offsets, feed and correction.
		q5_error_line("Probing had returned errors - autoleveling canceled.");
		return 0;
	}
	rotation(plane);
	float z = height_at_tool(plane);
	adjust_height(z, option);
	Q5_PLANNED(2) = q5_float_to_int(mul(Q5_STEPS_PER_MM(2), z));
	q5_update_current_position(1);
	q5_update_kinematics();
	q5_probe_end();
	q5_set_autolevel(1);
	if (option >= 2)
		q5_settings_store(0);
	q5_update_current_position(1);
	q5_report_position("G32 ");
	if (correction)
		q5_correction_enable(grid, 0);
	if (Q5_U8(Q5_CONFIG + 4) == 3)
		q5_home_axes(1, 1, 1);
	FEED = feed;
	return 1;
}
