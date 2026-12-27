#ifndef OPENQ5_STEP_QUEUE_H
#define OPENQ5_STEP_QUEUE_H

#include "interrupts.h"
#include "kinematics.h"
#include "limits.h"
#include "step_limits.h"
#include "step_pins.h"
#include "thermal_extruders.h"

#define STEP_ACTIVE Q5_U8(0x20000cc0)
#define STEP_MOVE Q5_U32(0x20000cd8)
#define STEP_COUNT Q5_U32(0x20000ce0)
#define STEP_HEAD Q5_U32(0x20000ce4)
#define STEP_BLOCKED Q5_U32(0x20000cf4)
#define STEP_TOTAL Q5_U32(0x20000cf8)
#define STEP_FAN_OVERRIDE Q5_U8(0x20002029)
#define STEP_FAN_IDLE Q5_U8(0x2000202a)
#define STEP_PAIR_A Q5_U8(0x2000202c)
#define STEP_PAIR_B Q5_U8(0x2000202d)
#define STEP_PENDING Q5_U16(0x2000202e)
#define STEP_REPEAT Q5_U32(0x20002038)
#define STEP_INTERVAL Q5_U32(0x20002048)
#define STEP_ELAPSED Q5_U32(0x2000ce68)
#define STEP_PROGRESS Q5_U32(0x2000ce6c)
#define STEP_RATE Q5_U32(0x2000ce70)
#define STEP_DELAY Q5_U32(Q5_CONFIG + 0xf4)
#define MOVE_FLAGS(m) Q5_U32((m) + 4)
#define MOVE_DIR(m) Q5_U8((m) + 0x10)
#define MOVE_LEFT(m) Q5_U32((m) + 0x194)

static inline uintptr_t step_select(void) {
	uintptr_t move = 0x20000000u + STEP_HEAD*0x198u;
	STEP_MOVE = move;
	STEP_ACTIVE = 1;
	return move;
}

static inline void step_release(void) {
	STEP_MOVE = 0;
	STEP_ACTIVE = 0;
}

static inline void step_pop(void) {
	if (++STEP_HEAD >= 8)
		STEP_HEAD = 0;
	step_release();
	q5_disable_interrupts();
	--STEP_COUNT;
	if (!STEP_COUNT)
		Q5_U8(Q5_MOTION + 0x110) &= 0xef;
}

// A warm-up record waits for enough queued moves before it is consumed.
static inline uint32_t step_warmup(uintptr_t move) {
	if (Q5_U8(move + 0xc) >= STEP_COUNT) {
		step_release();
		return 2000;
	}
	uint32_t wait = Q5_U32(move + 0x14);
	step_pop();
	return wait;
}

static inline void step_pause(void) {
	if (STEP_DELAY)
		step_delay(STEP_DELAY);
}

static inline void step_clear_axes(void) {
	for (unsigned i = 0; i < 3; ++i)
		step_level(i, 0);
}

static inline void step_start_ramp(uintptr_t move, uint32_t total) {
	STEP_TOTAL = total;
	if (!(Q5_U8(move) & 1))
		q5_plan_ramps(move);
	STEP_RATE = Q5_U32(STEP_MOVE + 0x18c);
	STEP_PROGRESS = 0;
	STEP_ELAPSED = 0;
	q5_disable_interrupts();
}

static inline void step_idle_fan(int aborted) {
	// The original re-reads the drive type even without an enable action.
	if (!step_xz_pair() && !step_xy_pair() && !step_xz_pair())
		(void)STEP_GEOMETRY;
	if ((aborted || STEP_COUNT == 0) && !STEP_FAN_OVERRIDE)
		q5_set_fan_duty(STEP_FAN_IDLE);
}

static inline void step_extrude(uintptr_t move) {
	Q5_U32(move + 0x34) -= Q5_U32(move + 0x24);
	if (Q5_I32(move + 0x34) < 0) {
		q5_set_extruder_step();
		Q5_U32(STEP_MOVE + 0x34) += STEP_TOTAL;
	}
}

// A paired drive accumulates two signed half-steps in byte counters.
// With geometry 10 the delta path enters this branch but updates neither.
static inline void step_motor(uintptr_t move, unsigned axis) {
	if (!step_coupled() || (axis == 1 && step_xz_pair()) || (axis == 2 && step_xy_pair())) {
		step_level(axis, 1);
		return;
	}
	int equal = !axis ? STEP_GEOMETRY == 1 || STEP_GEOMETRY == 8 :
		axis == 1 ? STEP_GEOMETRY == 2 : STEP_GEOMETRY == 9;
	int opposite = !axis ? STEP_GEOMETRY == 2 || STEP_GEOMETRY == 9 :
		axis == 1 ? STEP_GEOMETRY == 1 : STEP_GEOMETRY == 8;
	if (equal || opposite) {
		int delta = step_toward(MOVE_DIR(move), axis, 1) ? 1 : -1;
		STEP_PAIR_A += delta;
		STEP_PAIR_B += equal ? delta : -delta;
	}
}

static inline uint32_t ramp_delta(uintptr_t move, uint32_t elapsed) {
	int64_t product = (int64_t)Q5_I32(move + 0x184)*(int32_t)elapsed;
	return (uint32_t)(product >> 18);
}

static inline unsigned repeat_for(uint32_t rate) {
	return rate > 160000 ? 4 : rate > 80000 ? 2 : 1;
}

// The original UDIV returns zero for a zero divisor.
static inline uint32_t interval_for(uint32_t rate, unsigned repeat) {
	uint32_t divisor = rate / repeat;
	return divisor ? 21000000u / divisor : 0;
}

// 0x21288 and 0x22148. The delta path updates the timer fields before
// advancing the ramp. The linear path writes them after the ramp update.
static inline void step_ramp(uintptr_t move, uint32_t count, int delta) {
	uint32_t up = Q5_U16(move + 0x17c);
	uint32_t done = STEP_PROGRESS;
	unsigned repeat;
	uint32_t interval;
	if (up >= done) {
		uint32_t elapsed = STEP_ELAPSED;
		uint32_t rate = Q5_U32(move + 0x18c) + ramp_delta(move, elapsed);
		STEP_RATE = rate;
		uint32_t peak = Q5_U32(move + 0x188);
		if (rate > peak)
			STEP_RATE = peak;
		rate = STEP_RATE;
		repeat = repeat_for(rate);
		interval = interval_for(rate, repeat);
		if (delta) {
			STEP_REPEAT = repeat;
			STEP_INTERVAL = interval;
		}
		STEP_ELAPSED = elapsed + interval;
		STEP_PROGRESS = done + count;
	} else if (Q5_U16(move + 0x17e) >= (int32_t)MOVE_LEFT(move)) {
		if (!(MOVE_FLAGS(move) & 4)) {
			STEP_ELAPSED = 0;
			MOVE_FLAGS(move) |= 4;
		}
		uint32_t elapsed = STEP_ELAPSED;
		uint32_t dec = ramp_delta(move, elapsed);
		uint32_t rate = STEP_RATE;
		uint32_t end = Q5_U32(move + 0x190);
		rate = rate < dec || rate - dec < end ? end : rate - dec;
		repeat = repeat_for(rate);
		interval = interval_for(rate, repeat);
		if (delta) {
			STEP_REPEAT = repeat;
			STEP_INTERVAL = interval;
		}
		STEP_ELAPSED = elapsed + interval;
	} else {
		if (delta && up)
			return;
		repeat = repeat_for(Q5_U32(move + 0x188));
		if (delta)
			STEP_REPEAT = repeat;
		interval = Q5_U32(move + 0x178)*repeat;
		if (delta)
			STEP_INTERVAL = interval;
	}
	if (!delta) {
		STEP_REPEAT = repeat;
		STEP_INTERVAL = interval;
	}
}

#endif
