/* F103 delta subdivision shared by the queue and relative probe moves. */
#ifndef OPENQ5_DELTA_PRODUCER_H
#define OPENQ5_DELTA_PRODUCER_H

#include "motion_towers.h"
#include "queue_producer.h"

#define TOWER_POSITION(i) Q5_I32(0x20001fe0 + 4*(i))
#define TOWER_TOP Q5_I32(0x2000204c)
#define QUEUE_CACHE 0x20000ce8u
#define SEGMENT_COUNT(move) Q5_U8((move) + 0x68)
#define SEGMENT_SIZE(move) Q5_U32((move) + 0x6c)

static inline unsigned delta_directions(const int32_t change[4]) {
	unsigned axes = 0;
	for (unsigned i = 0; i < 4; ++i) {
		if (change[i])
			axes |= (change[i] > 0 ? 0x11u : 0x10u) << i;
	}
	return axes;
}

static inline float delta_mm(int32_t steps, unsigned axis) {
	return __builtin_fabsf(q5_float_multiply(q5_int_to_float(steps), Q5_MM_PER_STEP(axis)));
}

static inline float delta_length(unsigned axes, const float mm[5]) {
	float square = 0.0f;
	for (unsigned i = 0; i < 3; ++i) {
		if (axes & (0x10u << i))
			square = q5_float_add(queue_square(mm[i]), square);
	}
	return queue_max(q5_sqrt_single(square), mm[3]);
}

static inline void delta_wait(int optimize, int extra) {
	queue_wait_space();
	if (!STEP_COUNT && !QUEUE_COOLDOWN && optimize)
		queue_warmup(STEP_GEOMETRY == 1 ? 3 : 4, (uint8_t)extra);
}

// Pure extrusion has no tower record and does not refresh the fan byte.
static inline void delta_extrusion(int32_t change, int check, int optimize) {
	Q5_MOTION_FLAGS &= 0xfe;
	delta_wait(optimize, 1);
	uintptr_t move = queue_slot(STEP_TAIL);
	MOVE_FLAGS(move) = check ? 16 : 0;
	Q5_U32(move) = optimize ? 0 : 2;
	for (unsigned i = 0; i < 3; ++i)
		MOVE_STEPS(move, i) = 0;
	uint32_t amount = tower_magnitude(change);
	MOVE_STEPS(move, 3) = amount;
	Q5_U32(move + 0x10) = change < 0 ? 0x80 : 0x88;
	Q5_PLANNED(3) = (int32_t)Q5_DESTINATION(3);
	SEGMENT_COUNT(move) = 0;
	MOVE_AXIS(move) = 3;
	MOVE_LEFT(move) = amount;
	float length = q5_float_multiply(q5_int_to_float((int32_t)amount), Q5_MM_PER_STEP(3));
	MOVE_DISTANCE(move) = length;
	Q5_U8(move + 0x69) = QUEUE_GROUP++;
	float mm[5] = {0, 0, 0, length, -length};
	queue_finish(move, mm, 3, optimize);
}

// The segment count is truncated to a signed halfword. For Z-only
// motion the exact stock bias is one greater than the divisor.
static inline int delta_count(unsigned axes, float length, uint32_t z) {
	if (!(axes & 0x30))
		return (int16_t)((z + 43680u) / 43679u);
	float feed = QUEUE_FEED;
	float limited = queue_min(feed, QUEUE_LIMIT(2));
	float time = q5_float_divide(length, STEP_GEOMETRY == 3 ? limited : feed);
	int16_t rate = (int16_t)Q5_U16(axes & 0x80 ? 0x20002032 : 0x20002030);
	float segments = q5_float_multiply(q5_int_to_float(rate), time);
	int16_t n = q5_float_to_int(segments);
	return n < 2 ? 1 : n;
}

static inline uint16_t delta_invalid(uintptr_t segment, const int32_t xyz[3]) {
	q5_warning_text(STEP_GEOMETRY == 3 ? "Invalid delta coordinate - move ignored" :
		"Invalid coordinate - move ignored");
	q5_label_int(" x:", xyz[0]);
	q5_label_int(" y:", xyz[1]);
	q5_label_int_line(" z:", xyz[2]);
	Q5_U32(segment) = 0;
	for (unsigned i = 0; i < 3; ++i)
		Q5_U16(segment + 4 + 2*i) = 0;
	return UINT16_MAX;
}

// Convert one Cartesian point and store the three signed tower changes.
// Keep the two record boundaries visible for comparisons in the linked ELF.
static __attribute__((noinline, used)) int delta_store(uintptr_t segment, const int32_t xyz[3],
		int soft_limit, uint16_t *longest) {
	int32_t height[3];
	if (!motion_towers(QUEUE_CACHE, xyz, height))
		return 0;
	Q5_U32(segment) = 0;
	if (STEP_GEOMETRY == 3 && soft_limit) {
		int32_t top = TOWER_TOP;
		for (unsigned axis = 0; axis < 3; ++axis)
			if (height[axis] > top)
				height[axis] = top;
	}
	unsigned directions = 0;
	for (unsigned axis = 0; axis < 3; ++axis) {
		int32_t delta = (int32_t)((uint32_t)height[axis] - (uint32_t)TOWER_POSITION(axis));
		directions |= (delta > 0 ? 0x11u : 0x10u) << axis;
		uint16_t steps = tower_magnitude(delta);
		Q5_U16(segment + 4 + 2*axis) = steps;
		if (*longest < steps)
			*longest = steps;
		TOWER_POSITION(axis) = height[axis];
	}
	Q5_U32(segment) = directions;
	return 1;
}

// Only advance the planned position after the queue contains the record.
static __attribute__((noinline, used)) void delta_advance(const int32_t change[4]) {
	for (unsigned i = 0; i < 4; ++i)
		Q5_PLANNED(i) = (int32_t)((uint32_t)Q5_PLANNED(i) + (uint32_t)change[i]);
}

static inline uint16_t delta_segments(uintptr_t move, int soft_limit) {
	unsigned count = SEGMENT_COUNT(move);
	float stride[3];
	for (unsigned axis = 0; axis < 3; ++axis) {
		int32_t change = (int32_t)(Q5_DESTINATION(axis) - (uint32_t)Q5_PLANNED(axis));
		stride[axis] = q5_float_divide(q5_int_to_float(change), q5_uint_to_float(count));
	}
	uint16_t longest = 0;
	// The interrupt consumes the segment table from the high address down.
	for (unsigned i = 1; i <= count; ++i) {
		uintptr_t segment = move + 0x70 + 12*(count-i);
		int32_t xyz[3];
		for (unsigned axis = 0; axis < 3; ++axis) {
			float step = q5_float_multiply(stride[axis], q5_int_to_float(i));
			double position = q5_double_add(q5_float_to_double(step), 0.5);
			uint32_t rounded = q5_double_to_int(q5_floor_double(position));
			xyz[axis] = (int32_t)((uint32_t)Q5_PLANNED(axis) + rounded);
		}
		if (!delta_store(segment, xyz, soft_limit, &longest))
			return delta_invalid(segment, xyz);
	}
	return longest;
}

// The virtual axis 4 clocks all three towers. For extrusion-dominated
// moves the E count is rounded up to a multiple of the segment count.
static inline int delta_primary(uintptr_t move, float mm[5], unsigned *primary,
		const int32_t total[4], int parts, int per_part, int soft_limit) {
	uint16_t longest = delta_segments(move, soft_limit);
	if (longest == UINT16_MAX) {
		q5_warning_line("in queueDeltaMove to calculateDeltaSubSegments returns error.");
		return 0;
	}
	int32_t tower_steps = (int32_t)((uint32_t)longest * (uint32_t)per_part);
	int32_t e = MOVE_STEPS(move, 3);
	if (!tower_steps && !e && parts != 1) {
		if (STEP_GEOMETRY == 3 || STEP_GEOMETRY == 4)
			q5_error_line("No move in delta segment with > 1 segment. This should never happen and may cause a problem!");
		else
			q5_error_line("No move in segment with > 1 segment. This should never happen and may cause a problem!");
		return 0;
	}
	MOVE_AXIS(move) = 4;
	if (e < tower_steps) {
		MOVE_LEFT(move) = tower_steps;
		mm[4] = MOVE_DISTANCE(move);
		SEGMENT_SIZE(move) = longest;
		*primary = 0;
		if (STEP_GEOMETRY != 3 && (int32_t)tower_magnitude(total[0]) < (int32_t)tower_magnitude(total[2])
				&& (int32_t)tower_magnitude(total[1]) < (int32_t)tower_magnitude(total[2]))
			*primary = 2;
	} else {
		int32_t rounded = (int32_t)((uint32_t)e + (uint32_t)per_part - 1);
		uint32_t size = per_part ? rounded / per_part : 0;
		SEGMENT_SIZE(move) = size;
		*primary = 3;
		MOVE_LEFT(move) = size * (uint32_t)per_part;
		mm[4] = -MOVE_DISTANCE(move);
	}
	return 1;
}

// A multi-record move interpolates all four destinations from the
// starting coordinates. Extrusion uses a temporary zero origin.
static inline void delta_split(const uint32_t start[4], const int32_t total[4],
		int part, int parts, int32_t change[4], float mm[5]) {
	for (unsigned axis = 0; axis < 4; ++axis) {
		int32_t product = (int32_t)((uint32_t)part * (uint32_t)total[axis]);
		uint32_t position = start[axis] + (uint32_t)(product / parts);
		Q5_DESTINATION(axis) = position;
		change[axis] = (int32_t)(position - (uint32_t)Q5_PLANNED(axis));
		mm[axis] = delta_mm(change[axis], axis);
	}
}

// A direct call with Cartesian timing can leave the fifth interval
// untouched. In this case it persists between parts of the same move.
static inline void delta_finish(uintptr_t move, const float mm[5], unsigned axis, int optimize,
		int32_t *tower_interval) {
	int32_t ticks[5];
	float time = queue_intervals(move, mm, ticks);
	if (QUEUE_DELTA || (STEP_GEOMETRY == 3 && mm[4] >= 0.0f))
		*tower_interval = ticks[4];
	else
		ticks[4] = *tower_interval;
	queue_velocity(move, mm, ticks, time);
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

// Capture the caller's old stack words before allocating this larger frame.
static __attribute__((noinline)) int delta_produce(uint8_t check, uint8_t optimize, uint8_t soft_limit,
		float saved_e, int32_t tower_interval) {
	uint8_t fan = STEP_FAN_IDLE;
	int32_t total[4];
	float mm[5];
	for (unsigned i = 0; i < 4; ++i)
		total[i] = (int32_t)(Q5_DESTINATION(i) - (uint32_t)Q5_PLANNED(i));
	for (unsigned i = 0; i < 3; ++i)
		mm[i] = delta_mm(total[i], i);
	mm[3] = saved_e;
	if (!STEP_FAN_OVERRIDE) {
		float exact = q5_float_add(q5_float_multiply(q5_int_to_float(total[3]), QUEUE_SCALE), QUEUE_FRACTION);
		QUEUE_FRACTION = exact;
		total[3] = q5_float_to_int(exact);
		float whole = q5_int_to_float(total[3]);
		QUEUE_FRACTION = q5_float_subtract(exact, whole);
		float extrusion = q5_float_multiply(Q5_MM_PER_STEP(3), whole);
		QUEUE_FILAMENT = q5_float_add(QUEUE_FILAMENT, extrusion);
		mm[3] = __builtin_fabsf(extrusion);
	}
	unsigned axes = delta_directions(total);
	if (!(axes & 0x70)) {
		if (axes & 0x80)
			delta_extrusion(total[3], check, optimize);
		return 1;
	}

	float length = delta_length(axes, mm);
	int segments = delta_count(axes, length, tower_magnitude(total[2]));
	int parts = (segments + 21) / 22;
	int per_part = parts ? segments / parts : 0;
	uint32_t start[4];
	if (parts >= 2) {
		for (unsigned i = 0; i < 3; ++i)
			start[i] = (uint32_t)Q5_PLANNED(i);
		start[3] = 0;
		length = q5_float_divide(length, q5_int_to_float(parts));
	}
	Q5_MOTION_FLAGS &= 0xfe;
	delta_wait(optimize, parts >= 5 ? 4 : parts);
	uint32_t e = Q5_DESTINATION(3);
	Q5_PLANNED(3) = 0;
	for (int part = 1; part <= parts; ++part) {
		queue_wait_space();
		uintptr_t move = queue_slot(STEP_TAIL);
		int32_t change[4];
		if (parts == 1) {
			for (unsigned i = 0; i < 4; ++i)
				change[i] = total[i];
		} else {
			delta_split(start, total, part, parts, change, mm);
		}
		Q5_U32(move + 0x10) = delta_directions(change);
		for (unsigned i = 0; i < 4; ++i)
			MOVE_STEPS(move, i) = tower_magnitude(change[i]);
		MOVE_DISTANCE(move) = length;
		Q5_U32(move) = part == parts && !optimize ? 2 : 0;
		Q5_U8(move + 8) = fan;
		Q5_U8(move + 0x69) = QUEUE_GROUP;
		MOVE_FLAGS(move) = check ? 16 : 0;
		SEGMENT_COUNT(move) = per_part;
		unsigned primary;
		if (!delta_primary(move, mm, &primary, total, parts, per_part, soft_limit))
			return 0;
		delta_finish(move, mm, primary, optimize, &tower_interval);
		delta_advance(change);
	}
	Q5_DESTINATION(3) = e;
	Q5_PLANNED(3) = (int32_t)e;
	++QUEUE_GROUP;
	return 1;
}

#endif
