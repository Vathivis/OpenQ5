/* Common code in the four F103 queue producers. */
#ifndef OPENQ5_QUEUE_PRODUCER_H
#define OPENQ5_QUEUE_PRODUCER_H

#include "queue_planner.h"
#include "float_scale.h"
#include "numbers.h"
#include "numeric_arithmetic.h"
#include "numeric_convert.h"
#include "sd_receiver_io.h"
#include "single.h"
#include "single_runtime.h"
#include "thermal_periodic.h"

#define QUEUE_COOLDOWN Q5_U32(0x20000cd4)
#define QUEUE_GROUP Q5_U8(0x20002021)
#define QUEUE_FLAGS Q5_U8(0x20002028)
#define QUEUE_DELTA (Q5_U8(Q5_DERIVED + 0x7e) == 1)
#define QUEUE_FEED Q5_F32(0x200020c4)
#define QUEUE_SCALE Q5_F32(0x20002040)
#define QUEUE_FRACTION Q5_F32(0x2000203c)
#define QUEUE_FILAMENT Q5_F32(0x200020e8)
#define QUEUE_LIMIT(i) Q5_F32(Q5_MOTION + 0xac + 4*(i))
#define QUEUE_MIN_XY Q5_F32(0x2000208c)
#define QUEUE_MIN_Z Q5_F32(0x20002090)
#define MOVE_AXIS(m) Q5_U32((m) + 0xc)
#define MOVE_STEPS(m, i) Q5_U32((m) + 0x18 + 4*(i))
#define MOVE_VELOCITY(m, i) Q5_F32((m) + 0x38 + 4*(i))
#define MOVE_DISTANCE(m) Q5_F32((m) + 0x64)
#define MOVE_INTERVAL(m) Q5_U32((m) + 0x178)
#define QUEUE_CLOCK 21000000u

static inline void queue_wait_space(void) {
	uint8_t guard;
	for (;;) {
		q5_enter_critical(&guard, 0);
		unsigned count = STEP_COUNT;
		q5_leave_critical();
		if ((uint8_t)count < 8)
			return;
		q5_receive_commands();
		q5_periodic_service();
	}
}

static inline void queue_publish(void) {
	unsigned index = STEP_TAIL + 1;
	STEP_TAIL = index >= 8 ? 0 : index;
	QUEUE_FLAGS |= 0x10;
	uint8_t guard;
	q5_enter_critical(&guard, 0);
	++STEP_COUNT;
	q5_leave_critical();
}

static inline void queue_drop_warmup(void) {
	STEP_COUNT = 0;
	STEP_HEAD = STEP_TAIL;
	QUEUE_FLAGS &= 0xef;
}

static inline void queue_warmup(unsigned count, unsigned extra) {
	while (count) {
		uintptr_t move = queue_slot(STEP_TAIL);
		MOVE_FLAGS(move) = 1;
		Q5_U32(move) = 7;
		Q5_U32(move + 0x10) = 0;
		MOVE_AXIS(move) = --count + extra;
		if (STEP_GEOMETRY == 1) {
			Q5_U32(move + 0x14) = 300000;
			Q5_U8(move + 0x69) = QUEUE_GROUP++;
		} else {
			Q5_U32(move + 0x14) = 100000;
		}
		queue_publish();
	}
}

static inline float queue_square(float value) {
	return q5_float_multiply(value, value);
}

static inline float queue_min(float a, float b) {
	return a < b ? a : b;
}

static inline float queue_max(float a, float b) {
	return a < b ? b : a;
}

static inline float queue_ticks(uintptr_t move) {
	float feed = QUEUE_FEED;
	if (MOVE_DIR(move) & 0x30)
		feed = queue_max(QUEUE_MIN_XY, feed);
	float time = q5_float_divide(q5_float_multiply(QUEUE_CLOCK, MOVE_DISTANCE(move)), feed);
	if (STEP_COUNT < 10 && time < 250000.0f) {
		float gap = q5_float_multiply(q5_float_subtract(250000.0f, time), 3.0f);
		time = q5_float_add(q5_float_divide(gap, q5_uint_to_float(STEP_COUNT + 1)), time);
	}
	Q5_I32(move + 0x14) = q5_float_to_int(time);
	return time;
}

// Select the longest interval required by the active axes. Keep the
// unrounded duration when no limit changes the integer quotient.
static inline float queue_intervals(uintptr_t move, const float distance[5], int32_t ticks[5]) {
	float time = queue_ticks(move);
	float steps = q5_int_to_float((int32_t)MOVE_LEFT(move));
	int32_t nominal = q5_float_to_int(q5_float_divide(time, steps));
	int32_t interval = nominal;
	float rate = q5_float_divide(QUEUE_CLOCK, steps);
	unsigned axes = MOVE_DIR(move);
	for (unsigned i = 0; i < 4; ++i) {
		ticks[i] = 0;
		if (axes & (0x10u << i)) {
			float span = q5_float_multiply(rate, distance[i]);
			ticks[i] = q5_float_to_int(q5_float_divide(span, QUEUE_LIMIT(i)));
			if ((i == 3 || !QUEUE_DELTA) && ticks[i] >= interval)
				interval = ticks[i];
		}
	}
	ticks[4] = 0;
	if (STEP_GEOMETRY == 3 && distance[4] >= 0.0f) {
		float span = q5_float_multiply(rate, distance[4]);
		ticks[4] = q5_float_to_int(q5_float_divide(span, QUEUE_LIMIT(2)));
		if (ticks[4] >= interval)
			interval = ticks[4];
	}
	if (interval < 43)
		interval = 42;
	MOVE_INTERVAL(move) = interval;
	if (interval != nominal)
		time = q5_float_multiply(steps, q5_int_to_float(interval));
	if (QUEUE_DELTA)
		ticks[4] = interval;
	return time;
}

static inline void queue_velocity(uintptr_t move, const float distance[5], int32_t ticks[5], float time) {
	float rate = q5_float_divide(QUEUE_CLOCK, time);
	for (unsigned i = 0; i < 4; ++i) {
		float speed = 0.0f;
		if (MOVE_DIR(move) & (0x10u << i)) {
			float steps = q5_int_to_float((int32_t)MOVE_STEPS(move, i));
			ticks[i] = q5_float_to_int(q5_float_divide(time, steps));
			speed = q5_float_multiply(distance[i], rate);
			if (!(MOVE_DIR(move) & (1u << i)))
				speed = -speed;
		} else if (i == 3) {
			// A travel move retains the previous E speed in this slot.
			continue;
		}
		MOVE_VELOCITY(move, i) = speed;
	}
	MOVE_SPEED(move) = q5_float_multiply(MOVE_DISTANCE(move), rate);
}

static inline void queue_acceleration(uintptr_t move, const int32_t ticks[5]) {
	unsigned axes = MOVE_DIR(move);
	uintptr_t table = Q5_MOTION + ((axes & 0x88) == 0x88 ? 0x6c : 0x7c);
	float slowest = bits_float(0x58635fa9);
	for (unsigned i = 0; i < 4; ++i) {
		if (axes & (0x10u << i)) {
			float acceleration = q5_uint_to_float(Q5_U32(table + 4*i));
			float product = q5_float_multiply(acceleration, q5_int_to_float(ticks[i]));
			slowest = queue_min(slowest, product);
		}
	}
	if (!QUEUE_DELTA) {
		int32_t half = (int32_t)MOVE_STEPS(move, MOVE_AXIS(move)) >> 1;
		for (int i = 3; i >= 0; --i)
			Q5_I32(move + 0x28 + 4*i) = half;
	} else {
		Q5_I32(move + 0x34) = (int32_t)MOVE_LEFT(move) >> 1;
	}
	Q5_F32(move + 0x4c) = q5_float_divide(1.0f, MOVE_SPEED(move));
	float primary = q5_int_to_float(ticks[MOVE_AXIS(move)]);
	uint32_t accel = q5_float_to_uint(q5_float_divide(slowest, primary));
	Q5_U32(move + 0x180) = accel;
	double scaled = q5_double_multiply(q5_float_to_double(q5_uint_to_float(accel)), 262144.0);
	Q5_U32(move + 0x184) = q5_double_to_uint(q5_double_divide(scaled, QUEUE_CLOCK));
	double length = q5_double_multiply(q5_float_to_double(MOVE_DISTANCE(move)), 2.0);
	double energy = q5_double_multiply(q5_float_to_double(slowest), length);
	energy = q5_double_multiply(q5_float_to_double(MOVE_SPEED(move)), energy);
	MOVE_ENERGY(move) = q5_double_to_float(q5_double_divide(energy, QUEUE_CLOCK));
}

static inline float queue_minimum(uintptr_t move, unsigned axis) {
	float minimum = q5_float_multiply(0.5f, Q5_F32(0x200020d0));
	unsigned axes = MOVE_DIR(move);
	if (STEP_GEOMETRY != 3 && (axes & 0x40)) {
		float z = q5_float_multiply(0.5f, Q5_F32(0x200020d4));
		float speed = __builtin_fabsf(MOVE_VELOCITY(move, 2));
		if (!(axes & 0x30))
			minimum = z;
		else if (z < speed)
			minimum = queue_min(minimum, q5_float_divide(q5_float_multiply(z, MOVE_SPEED(move)), speed));
	}
	if (axes & 0x80) {
		float jerk = Q5_F32(Q5_U32(0x20001748) + 0x20);
		if (!(axes & 0x70)) {
			minimum = q5_float_multiply(0.5f, jerk);
		} else {
			double speed = q5_float_to_double(__builtin_fabsf(MOVE_VELOCITY(move, 3)));
			double half = q5_double_multiply(q5_float_to_double(jerk), 0.5);
			double bound = q5_double_multiply(q5_float_to_double(MOVE_SPEED(move)), half);
			minimum = queue_min(minimum, q5_double_to_float(q5_double_divide(bound, speed)));
		}
	}
	if (axis < 2)
		minimum = queue_max(QUEUE_MIN_XY, minimum);
	else if (axis == 2)
		minimum = queue_max(QUEUE_MIN_Z, minimum);
	return queue_min(minimum, MOVE_SPEED(move));
}

static inline void queue_finish(uintptr_t move, const float distance[5], unsigned axis, int optimize) {
	int32_t ticks[5];
	float time = queue_intervals(move, distance, ticks);
	queue_velocity(move, distance, ticks, time);
	queue_acceleration(move, ticks);
	float minimum = queue_minimum(move, axis);
	MOVE_MINIMUM(move) = MOVE_EXIT(move) = MOVE_ENTRY(move) = minimum;
	float top = queue_square(MOVE_SPEED(move));
	if (q5_float_add(queue_square(MOVE_ENTRY(move)), MOVE_ENERGY(move)) >= top)
		MOVE_FLAGS(move) |= 2;
	Q5_U32(move + 0x188) = QUEUE_CLOCK / MOVE_INTERVAL(move);
	q5_plan_queue();
	if (optimize)
		QUEUE_COOLDOWN = 70;
	queue_publish();
}

#endif
