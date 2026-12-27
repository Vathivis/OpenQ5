#include "step_delta.h"
#include "delta_endstops.h"
#include "report.h"
#include "step_queue.h"

#define SEGMENT Q5_U32(0x20000cfc)
#define SEGMENT_SIZE Q5_U32(0x20000d00)
#define SEGMENT_LEFT Q5_U32(0x20000d04)
#define SEGMENTS(m) Q5_U8((m) + 0x68)
#define STEP_Z_POSITION Q5_U32(0x2000201c)

// Segments are consumed from the end of the move's 12-byte record array.
static void load_segment(uintptr_t move, int first) {
	uint8_t index = --SEGMENTS(move);
	SEGMENT = move + 0x70 + 12*index;
	if (first) {
		for (unsigned i = 0; i < 3; ++i)
			step_enable(i);
		for (unsigned i = 0; i < 3; ++i)
			step_direction(i, step_toward(Q5_U8(SEGMENT), i, 1));
		if (STEP_GEOMETRY == 3)
			Q5_U32(move + 0x10) |= Q5_U32(SEGMENT);
	}
	uint32_t half = Q5_I32(move + 0x6c) >> 1;
	Q5_U32(move + 0x30) = half;
	Q5_U32(move + 0x2c) = half;
	Q5_U32(move + 0x28) = half;
	if (first)
		SEGMENT_SIZE = Q5_U32(move + 0x6c);
	SEGMENT_LEFT = Q5_U32(move + 0x6c);
	if (!first) {
		for (unsigned i = 0; i < 3; ++i)
			step_direction(i, Q5_U8(SEGMENT) & (1u << i));
	}
}

static uint32_t start_move(void) {
	uintptr_t move = step_select();
	if (MOVE_FLAGS(move) & 0x80) {
		if (STEP_BLOCKED != move) {
			q5_enable_interrupts();
			STEP_BLOCKED = STEP_MOVE;
			q5_label_int_line("BLK ", (int32_t)STEP_COUNT);
		}
		step_release();
		return 2000;
	}
	q5_enable_interrupts();
	STEP_BLOCKED = UINT32_MAX;
	move = STEP_MOVE;
	if (!(Q5_DEBUG & 0x20)) {
		if (MOVE_FLAGS(move) & 1)
			return step_warmup(move);
		if (Q5_PROBE_ENABLED != 1 || !(Q5_MOTION_FLAGS & 0x40) || (int32_t)STEP_Z_HIT < 0) {
			if (MOVE_DIR(move) & 0x80)
				q5_enable_extruder();
			move = STEP_MOVE;
			Q5_U32(move) |= 6;
			if (SEGMENTS(move))
				load_segment(move, 1);
			else
				SEGMENT = 0;
			move = STEP_MOVE;
			step_start_ramp(move, MOVE_LEFT(move));
			q5_extruder_direction(step_toward(MOVE_DIR(STEP_MOVE), 3, 1));
			if (!STEP_FAN_OVERRIDE)
				q5_set_fan_duty(Q5_U8(STEP_MOVE + 8));
			return STEP_INTERVAL;
		}
	}
	step_pop();
	(void)STEP_COUNT;
	return 1000;
}

// A limit hit also discards subsequent unlocked records of this move.
static uint32_t endstop_abort(void) {
	uintptr_t move = STEP_MOVE;
	MOVE_LEFT(move) = 0;
	SEGMENT = 0;
	uint8_t group = Q5_U8(move + 0x69);
	for (;;) {
		step_pop();
		if (!STEP_COUNT)
			break;
		move = step_select();
		if ((MOVE_FLAGS(move) & 0x80) || Q5_U8(move + 0x69) != group)
			break;
	}
	step_release();
	step_idle_fan(1);
	return STEP_INTERVAL;
}

static void step_segment(void) {
	for (unsigned i = 0; i < 3; ++i) {
		uintptr_t segment = SEGMENT;
		if (!(Q5_U8(segment) & (0x10u << i)))
			continue;
		uintptr_t move = STEP_MOVE;
		uintptr_t error = move + 0x28 + 4*i;
		Q5_U32(error) -= Q5_U16(segment + 4 + 2*i);
		if (Q5_I32(error) < 0) {
			step_motor(move, i);
			Q5_U32(STEP_MOVE + 0x28 + 4*i) += SEGMENT_SIZE;
			if (i == 2)
				STEP_Z_POSITION += step_toward(Q5_U8(SEGMENT), 2, 1) ? 1u : UINT32_MAX;
		}
	}
	--SEGMENT_LEFT;
}

static void end_pulse(void) {
	step_pause();
	step_clear_axes();
	q5_clear_extruder_step();
}

// 0x209b0. First call selects the move. Later calls emit a group of
// pulses, advance the speed ramp and return the next timer interval.
uint32_t q5_step_delta_queue(void) {
	if (!STEP_ACTIVE)
		return start_move();
	q5_enable_interrupts();
	if (SEGMENT && q5_delta_endstops(SEGMENT, STEP_MOVE, (MOVE_FLAGS(STEP_MOVE) >> 4) & 1))
		return endstop_abort();

	int32_t count = MOVE_LEFT(STEP_MOVE);
	int32_t repeat = STEP_REPEAT;
	if (count > repeat)
		count = repeat;
	q5_disable_interrupts();
	for (int32_t i = 0; i < count; ++i) {
		if (i)
			step_pause();
		else
			(void)STEP_DELAY;
		step_extrude(STEP_MOVE);
		if (SEGMENT)
			step_segment();
		if (i + 1 < count)
			end_pulse();
		if (!SEGMENT_LEFT) {
			if (SEGMENTS(STEP_MOVE) && SEGMENT) {
				if (STEP_PENDING)
					q5_babystep();
				load_segment(STEP_MOVE, 0);
			} else {
				SEGMENT = 0;
			}
		}
	}
	q5_enable_interrupts();
	uintptr_t move = STEP_MOVE;
	step_ramp(move, count, 1);
	MOVE_LEFT(move) -= count;
	if ((int32_t)MOVE_LEFT(move) < 1 || !(MOVE_DIR(move) & 0xf0)) {
		step_pop();
		step_idle_fan(0);
		STEP_INTERVAL >>= 1;
	}
	end_pulse();
	return STEP_INTERVAL;
}
