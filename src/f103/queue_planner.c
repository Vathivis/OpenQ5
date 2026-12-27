/* F103 queue look-ahead. The new record is at STEP_TAIL and has not
 * yet been counted. A blocked record prevents the ISR from taking it. */
#include "queue_planner.h"
#include "float_scale.h"
#include "numbers.h"
#include "numeric_arithmetic.h"
#include "single.h"
#include "single_runtime.h"

enum { RAMP_READY = 1, EXIT_FIXED = 2, ENTRY_FIXED = 4, BLOCKED = 128 };

// 0x389d0 and 0x38b08. The original does not restore an earlier mask.
void q5_queue_unlock(void) {
	__asm__ volatile ("cpsie i" ::: "memory");
}

void q5_queue_lock(void) {
	__asm__ volatile ("cpsid i" ::: "memory");
}

// Skip the active record and reserve at least 36,000 timer ticks.
// Look back from the new record only as far as the last fixed exit.
static unsigned first_adjustable(unsigned index) {
	unsigned keep = STEP_HEAD, tail = STEP_TAIL;
	if (keep != tail)
		keep = queue_next(keep);
	uint32_t ticks = 0;
	while (keep != tail && ticks < 36000) {
		ticks += Q5_U32(queue_slot(keep) + 0x14);
		keep = queue_next(keep);
	}
	while (index != keep && !(Q5_U8(queue_slot(index)) & EXIT_FIXED))
		index = queue_prev(index);
	if (index != tail && (Q5_U8(queue_slot(index)) & EXIT_FIXED))
		index = queue_next(index);
	return index;
}

static float square(float x) {
	return q5_float_multiply(x, x);
}

static float speed_change(uintptr_t next, uintptr_t last, unsigned axis) {
	unsigned offset = 0x38 + 4*axis;
	return q5_float_subtract(Q5_F32(next + offset), Q5_F32(last + offset));
}

static float limit_axis(float factor, float limit, float change) {
	float magnitude = bits_float(float_bits(change) & ~Q5_F_SIGN);
	if (limit < magnitude) {
		float ratio = q5_float_divide(limit, magnitude);
		return factor < ratio ? factor : ratio;
	}
	return factor;
}

static float junction_speed(uintptr_t last, uintptr_t next) {
	float a = MOVE_SPEED(next), b = MOVE_SPEED(last);
	float speed = a < b ? a : b;
	float dx = speed_change(next, last, 0), dy = speed_change(next, last, 1);
	float dz = speed_change(next, last, 2);
	float xy2 = q5_float_add(square(dx), square(dy));
	float xyz = q5_sqrt_single(q5_float_add(xy2, square(dz)));
	float xy = q5_sqrt_single(xy2);
	float limit = Q5_F32(0x200020d0);
	float change = STEP_GEOMETRY == 3 ? xyz : xy;
	float factor = 1.0f;
	if (limit < change) {
		factor = q5_float_divide(limit, change);
		// The lower bound uses a double after the first float product.
		if (2.0 * (double)q5_float_multiply(factor, speed) < (double)limit)
			factor = q5_double_to_float(q5_double_divide(limit, 2.0 * (double)speed));
	}
	if (STEP_GEOMETRY != 3 && ((MOVE_DIR(last) | MOVE_DIR(next)) & 0x40))
		factor = limit_axis(factor, Q5_F32(0x200020d4), dz);
	uintptr_t tool = Q5_U32(0x20001748);
	factor = limit_axis(factor, Q5_F32(tool + 0x20), speed_change(next, last, 3));
	return q5_float_multiply(speed, factor);
}

static float accelerated(uintptr_t move, float edge) {
	return q5_sqrt_single(q5_float_add(MOVE_ENERGY(move), square(edge)));
}

static float reachable(uintptr_t move, float edge) {
	return MOVE_FLAGS(move) & 2 ? MOVE_SPEED(move) : accelerated(move, edge);
}

// Bound the entry speed of each record by its available braking distance.
static void backward_pass(unsigned first) {
	unsigned index = STEP_TAIL;
	uintptr_t next = queue_slot(index);
	float edge = MOVE_EXIT(next);
	while (index != first) {
		index = queue_prev(index);
		uintptr_t last = queue_slot(index);
		MOVE_FLAGS(last) |= BLOCKED;
		float speed = reachable(next, edge);
		float limit = MOVE_JUNCTION(last);
		if (speed >= limit) {
			if (!q5_float_equal(MOVE_EXIT(last), limit)) {
				Q5_U32(last) &= ~RAMP_READY;
				float low = MOVE_MINIMUM(last);
				MOVE_EXIT(last) = low < limit ? limit : low;
			}
			if (!q5_float_equal(MOVE_ENTRY(next), limit)) {
				float low = MOVE_MINIMUM(next);
				MOVE_ENTRY(next) = low < limit ? limit : low;
				Q5_U32(next) &= ~RAMP_READY;
			}
		} else {
			float low = MOVE_MINIMUM(next);
			MOVE_ENTRY(next) = low < speed ? speed : low;
			low = MOVE_MINIMUM(last);
			MOVE_EXIT(last) = speed < low ? low : speed;
			Q5_U32(last) &= ~RAMP_READY;
			Q5_U32(next) &= ~RAMP_READY;
		}
		edge = MOVE_EXIT(last);
		next = last;
	}
}

// Apply the acceleration bound in travel order and mark fixed edges.
static void forward_pass(unsigned first) {
	uintptr_t next = queue_slot(first);
	float entry = MOVE_ENTRY(next);
	while (first != STEP_TAIL) {
		uintptr_t last = next;
		first = queue_next(first);
		next = queue_slot(first);
		float speed = reachable(last, entry);
		int limited = !(MOVE_EXIT(last) < speed);
		if (limited)
			Q5_U32(last) = (Q5_U32(last) & ~7u) | ENTRY_FIXED | EXIT_FIXED;
		float low = MOVE_MINIMUM(last);
		if (entry < low) {
			entry = low;
			speed = accelerated(last, entry);
			if (!limited)
				MOVE_EXIT(last) = speed;
		}
		MOVE_ENTRY(last) = entry;
		if (limited)
			MOVE_EXIT(last) = low < speed ? speed : low;
		float limit = MOVE_JUNCTION(last);
		float exit = MOVE_EXIT(last);
		entry = exit < limit ? exit : limit;
		low = MOVE_MINIMUM(next);
		if (entry < low)
			entry = low;
		MOVE_ENTRY(next) = entry;
		if (limited || q5_float_equal(exit, limit)) {
			if (!limited)
				Q5_U32(last) |= EXIT_FIXED;
			Q5_U32(next) |= ENTRY_FIXED;
		}
		if (!limited)
			Q5_U32(last) &= ~RAMP_READY;
	}
	float low = MOVE_MINIMUM(next);
	MOVE_ENTRY(next) = low < entry ? entry : low;
}

// 0x1de6c. Publish recalculated ramps one slot at a time. Only the
// transfer of the blocked flag between adjacent records is atomic.
void q5_plan_queue(void) {
	unsigned first = STEP_TAIL;
	uintptr_t next = queue_slot(first);
	uint8_t guard;
	q5_enter_critical(&guard, 0);
	first = first_adjustable(first);
	uintptr_t start = queue_slot(first);
	MOVE_FLAGS(start) |= BLOCKED;
	q5_queue_unlock();
	if (start == next) {
		Q5_U32(next) |= ENTRY_FIXED;
	} else {
		uintptr_t last = queue_slot(queue_prev(STEP_TAIL));
		int was_e = (MOVE_DIR(last) & 0xf0) == 0x80;
		int now_e = (MOVE_DIR(next) & 0xf0) == 0x80;
		if (was_e != now_e) {
			MOVE_JUNCTION(last) = MOVE_ENTRY(next);
			Q5_U32(last) |= EXIT_FIXED;
			Q5_U32(next) |= ENTRY_FIXED;
			q5_plan_ramps(next);
			MOVE_FLAGS(start) &= ~BLOCKED;
			q5_leave_critical();
			return;
		}
		MOVE_JUNCTION(last) = junction_speed(last, next);
		backward_pass(first);
		forward_pass(first);
		do {
			uintptr_t move = queue_slot(first);
			q5_plan_ramps(move);
			q5_queue_lock();
			MOVE_FLAGS(move) &= ~BLOCKED;
			first = queue_next(first);
			MOVE_FLAGS(queue_slot(first)) |= BLOCKED;
			q5_queue_unlock();
		} while (first != STEP_TAIL);
	}
	q5_plan_ramps(next);
	MOVE_FLAGS(next) &= ~BLOCKED;
	q5_leave_critical();
}
