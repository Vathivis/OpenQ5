#include "step_linear.h"
#include "step_queue.h"

static void enable_drives(void) {
	uint8_t axes = MOVE_DIR(STEP_MOVE);
	if (step_coupled()) {
		int xy = step_xy_pair();
		// The XZ branch also uses the X/Y mask 0x30.
		if (axes & 0x30) {
			step_enable(0);
			step_enable(xy ? 1 : 2);
		}
		unsigned single = xy ? 2 : 1;
		if (MOVE_DIR(STEP_MOVE) & (0x10u << single))
			step_enable(single);
	} else {
		for (unsigned i = 0; i < 3; ++i)
			if (MOVE_DIR(STEP_MOVE) & (0x10u << i))
				step_enable(i);
	}
	if (MOVE_DIR(STEP_MOVE) & 0x80)
		q5_enable_extruder();
}

static int32_t signed_distance(uintptr_t move, unsigned axis) {
	uint32_t distance = Q5_U32(move + 0x18 + 4*axis);
	return MOVE_DIR(move) & (1u << axis) ? distance : 0u - distance;
}

static void set_directions(void) {
	if (step_coupled()) {
		int32_t x = signed_distance(STEP_MOVE, 0);
		int xy = step_xy_pair();
		unsigned single = xy ? 2 : 1;
		unsigned other = xy ? 1 : 2;
		step_direction(single, step_toward(MOVE_DIR(STEP_MOVE), single, 1));
		int32_t distance = signed_distance(STEP_MOVE, other);
		step_direction(0, (int32_t)((uint32_t)x + distance) >= 0);
		int subtract = STEP_GEOMETRY == (xy ? 1 : 8);
		step_direction(other, subtract ? distance < x : distance >= x);
	} else {
		for (unsigned i = 0; i < 3; ++i)
			step_direction(i, step_toward(MOVE_DIR(STEP_MOVE), i, 1));
	}
	q5_extruder_direction(step_toward(MOVE_DIR(STEP_MOVE), 3, 1));
}

static uint32_t start_linear(void) {
	uintptr_t move = step_select();
	if (MOVE_FLAGS(move) & 0x80) {
		step_release();
		return 2000;
	}
	q5_enable_interrupts();
	STEP_BLOCKED = UINT32_MAX;
	if (Q5_DEBUG & 0x20) {
		step_pop();
		return 1000;
	}
	move = STEP_MOVE;
	if (MOVE_FLAGS(move) & 1)
		return step_warmup(move);

	enable_drives();
	Q5_U32(STEP_MOVE) |= 6;
	q5_enable_interrupts();
	move = STEP_MOVE;
	step_start_ramp(move, Q5_U32(move + 0x18 + 4*Q5_U32(move + 0xc)));
	set_directions();
	if (!STEP_FAN_OVERRIDE)
		q5_set_fan_duty(Q5_U8(STEP_MOVE + 8));
	return STEP_INTERVAL;
}

static void linear_limits(uintptr_t move) {
	if (MOVE_FLAGS(move) & 0x10) {
		q5_sample_endstops();
		for (unsigned i = 0; i < 2; ++i) {
			unsigned dir = MOVE_DIR(move);
			if ((dir & (0x10u << i)) && step_contact(i, (dir >> i) & 1))
				stop_axis(move, i);
		}
		if (Q5_PROBE_ENABLED == 1 && (Q5_MOTION_FLAGS & 0x40) &&
				step_toward(MOVE_DIR(move), 2, 0) && Q5_PROBE_ENABLED == 1 && (Q5_STABLE & 0x80)) {
			stop_axis(move, 2);
			STEP_Z_HIT = MOVE_LEFT(move);
		} else if (step_toward(MOVE_DIR(move), 2, 0) && step_contact(2, 0)) {
			stop_axis(move, 2);
		} else if (step_toward(MOVE_DIR(move), 2, 1) && step_contact(2, 1)) {
			if (Q5_ENDSTOP_ENABLED(5) == 1)
				STEP_Z_HIT = MOVE_LEFT(move);
			stop_axis(move, 2);
		}
	} else if ((Q5_MOTION_FLAGS & 0x40) && step_toward(MOVE_DIR(move), 2, 0) && Q5_PROBE_ENABLED == 1) {
		q5_sample_endstops();
		if (Q5_PROBE_ENABLED == 1 && (Q5_STABLE & 0x80)) {
			stop_axis(move, 2);
			STEP_Z_HIT = MOVE_LEFT(move);
		}
	}
}

// A full pulse consumes two half-steps of the same sign.
static void paired_pulse(uintptr_t counter, unsigned axis) {
	static const uint8_t pins[] = {50, 12, 33};
	int pending = (int8_t)Q5_U8(counter);
	if (pending < -1 || pending > 1) {
		q5_pin_write(pins[axis], 1);
		if (Q5_U8(Q5_CONFIG + 0x121 + axis) == 1)
			q5_pin_write(UINT32_MAX, 1);
		Q5_U8(counter) += pending < 0 ? 2 : -2;
	}
}

static void linear_pulse(void) {
	step_extrude(STEP_MOVE);
	for (unsigned axis = 0; axis < 3; ++axis) {
		uintptr_t move = STEP_MOVE;
		uintptr_t error = move + 0x28 + 4*axis;
		Q5_U32(error) -= Q5_U32(move + 0x18 + 4*axis);
		if (Q5_I32(error) < 0) {
			step_motor(move, axis);
			Q5_U32(STEP_MOVE + 0x28 + 4*axis) += STEP_TOTAL;
		}
	}
	if (step_coupled()) {
		int xy = step_xy_pair();
		if (step_coupled()) {
			paired_pulse(0x2000202c, 0);
			paired_pulse(0x2000202d, xy ? 1 : 2);
		}
	}
	step_pause();
	q5_clear_extruder_step();
	--MOVE_LEFT(STEP_MOVE);
	step_clear_axes();
}

// 0x21528. The linear path decrements remaining steps for each pulse
// before deciding whether to decelerate.
uint32_t q5_step_linear_queue(void) {
	if (!STEP_ACTIVE)
		return start_linear();
	linear_limits(STEP_MOVE);
	int32_t count = STEP_REPEAT;
	int32_t remaining = MOVE_LEFT(STEP_MOVE);
	if (remaining < count)
		count = remaining;
	for (int32_t i = 0; i < count; ++i) {
		if (i)
			step_pause();
		else
			(void)STEP_DELAY;
		linear_pulse();
	}

	q5_enable_interrupts();
	uintptr_t move = STEP_MOVE;
	step_ramp(move, count, 0);
	uint32_t interval = STEP_INTERVAL;
	if ((int32_t)MOVE_LEFT(move) < 1 || !(MOVE_DIR(move) & 0xf0)) {
		step_pop();
		step_idle_fan(0);
		interval = (int32_t)interval >> 1;
		STEP_INTERVAL = interval;
	}
	if (STEP_PENDING) {
		q5_disable_interrupts();
		q5_babystep();
	}
	return interval;
}
