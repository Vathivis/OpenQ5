#include "sd_home_xyz.h"
#include "sd_homing.h"
#include "thermal_periodic.h"

#define TOOL_COUNT ((int8_t)Q5_U8(Q5_CONFIG + 0x74))
#define TOOL_OFFSET(tool, axis) Q5_I32((tool) + 4 + 4*(axis))
#define ACTIVE_TOOL Q5_U32(Q5_HEATERS + 0x24)
#define BACKOFF(axis) Q5_F32(Q5_DERIVED + 0x80 + 4*(axis))
#define LIFT Q5_F32(Q5_MOTION + 0x12c)

static void move_axis(unsigned axis, int32_t steps, float feed, int check) {
	q5_probe_move(axis == 0 ? steps : 0, axis == 1 ? steps : 0, axis == 2 ? steps : 0,
		0, feed, 1, check, 1);
}

static void sync_towers(void) {
	if (Q5_U8(Q5_DERIVED + 0x7e) == 1)
		home_towers();
}

// Include zero in the search for the tool that limits X or Y travel.
static int32_t tool_limit(unsigned axis) {
	int32_t limit = 0;
	if (axis < 2 && TOOL_COUNT >= 2) {
		for (int i = 0; i < TOOL_COUNT; ++i) {
			int32_t offset = TOOL_OFFSET(Q5_EXTRUDERS + Q5_EXTRUDER_BYTES*i, axis);
			if (Q5_HOME_DIR(axis) < 0 ? offset > limit : offset < limit)
				limit = offset;
		}
	}
	return limit;
}

static void set_limit(unsigned axis, uint32_t limit) {
	Q5_PLANNED(axis) = (int32_t)(Q5_HOME_DIR(axis) == -1 ?
		Q5_MIN_STEPS(axis) - limit : Q5_MAX_STEPS(axis) + limit);
	sync_towers();
}

static float directed_steps(unsigned axis, float steps) {
	return q5_float_multiply(steps, q5_int_to_float(Q5_HOME_DIR(axis)));
}

static void slow_move(unsigned axis, int approach) {
	float distance = BACKOFF(axis);
	float feed = q5_float_divide(Q5_HOME_FEED(axis), 3);
	float scale = Q5_STEPS_PER_MM(axis);
	if (approach)
		scale = q5_float_multiply(scale, 2);
	float steps = directed_steps(axis, q5_float_multiply(distance, scale));
	move_axis(axis, q5_float_to_int(approach ? steps : -steps), feed, approach);
}

static void finish_xy(unsigned axis, uint32_t limit) {
	// X checks the endstop on both final moves. Y passes zero.
	int check = axis == 0;
	if (home_positive(Q5_HOME_CLEARANCE(axis))) {
		float steps = q5_float_multiply(Q5_STEPS_PER_MM(axis), Q5_HOME_CLEARANCE(axis));
		move_axis(axis, q5_float_to_int(-directed_steps(axis, steps)), Q5_HOME_FEED(axis), check);
	}
	set_limit(axis, limit);
	if (TOOL_COUNT >= 2) {
		uint32_t active = (uint32_t)TOOL_OFFSET(ACTIVE_TOOL, axis);
		uint32_t delta = Q5_HOME_DIR(axis) < 0 ? active - limit : limit - active;
		move_axis(axis, (int32_t)(delta * (uint32_t)Q5_HOME_DIR(axis)), Q5_HOME_FEED(axis), check);
	}
}

static void finish_z(void) {
	int32_t adjust = 0;
	if (Q5_HOME_DIR(2) < 0 && Q5_ENDSTOP_ENABLED(2) == 1 && Q5_PROBE_ENABLED == 1)
		adjust = q5_float_to_int(-q5_float_multiply(Q5_STEPS_PER_MM(2), Q5_F32(Q5_MIRROR + 0x328)));
	float scale = Q5_STEPS_PER_MM(2);
	if (home_positive(Q5_HOME_CLEARANCE(2))) {
		float steps = directed_steps(2, q5_float_multiply(scale, Q5_HOME_CLEARANCE(2)));
		adjust = q5_float_to_int(q5_float_subtract(q5_int_to_float(adjust), steps));
	}
	float lift = LIFT;
	if (Q5_HOME_DIR(2) < 0)
		adjust = q5_float_to_int(q5_float_add(q5_int_to_float(adjust), q5_float_multiply(scale, lift)));
	else
		Q5_PLANNED(2) = q5_float_to_int(q5_float_subtract(q5_int_to_float(Q5_PLANNED(2)),
			q5_float_multiply(lift, scale)));
	// Even a zero adjustment submits a move with endstop checking off.
	move_axis(2, adjust, Q5_HOME_FEED(2), 0);
	float position;
	if (Q5_HOME_DIR(2) == -1)
		position = q5_int_to_float((int32_t)Q5_MIN_STEPS(2));
	else
		position = q5_float_subtract(q5_int_to_float((int32_t)Q5_MAX_STEPS(2)),
			q5_float_multiply(LIFT, Q5_STEPS_PER_MM(2)));
	Q5_PLANNED(2) = q5_float_to_int(position);
	if (TOOL_COUNT >= 1)
		Q5_PLANNED(2) = (int32_t)((uint32_t)Q5_PLANNED(2) - TOOL_OFFSET(ACTIVE_TOOL, 2));
	sync_towers();
}

static void home_axis(unsigned axis) {
	if (!(Q5_ENDSTOP_ENABLED(axis) == 1 && Q5_HOME_DIR(axis) == -1) &&
			!(Q5_ENDSTOP_ENABLED(axis + 3) == 1 && Q5_HOME_DIR(axis) == 1))
		return;
	Q5_U32(Q5_MOTION + 0xf0 + 4*axis) = 0;
	uint32_t limit = (uint32_t)tool_limit(axis);
	uint32_t span = Q5_MAX_STEPS(axis) - Q5_MIN_STEPS(axis);
	uint32_t travel = (uint32_t)Q5_HOME_DIR(axis) * span;
	Q5_PLANNED(axis) = (int32_t)(0u - travel);
	if (axis != 0)
		Q5_HOME_FLAGS |= 0x40;
	sync_towers();
	move_axis(axis, (int32_t)(2*travel), Q5_HOME_FEED(axis), 1);
	set_limit(axis, limit);
	slow_move(axis, 0);
	slow_move(axis, 1);
	Q5_HOME_FLAGS &= 0xbf;
	if (axis == 2)
		finish_z();
	else
		finish_xy(axis, limit);
}

// 0x176f4. Only X waits for motion and sets bit 6 before the switch check.
// With no usable switch the application leaves this bit set.
void q5_home_x(void) {
	q5_wait_motion();
	Q5_HOME_FLAGS |= 0x40;
	home_axis(0);
}

// 0x17960
void q5_home_y(void) {
	home_axis(1);
}

// 0x17bcc
void q5_home_z(void) {
	home_axis(2);
}
