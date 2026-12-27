/* F103 Cartesian motion, with optional mesh subdivision. */
#include "cartesian_queue.h"
#include "correction.h"
#include "queue_producer.h"

#define CURRENT_CORRECTION Q5_I32(Q5_MOTION + 0x11c)
// The Thumb frame pointer is below the saved frame pointer and LR.
#define ENTRY_SP ((uintptr_t)__builtin_frame_address(0) + 2*sizeof(uint32_t))

static int32_t scale_extrusion(int32_t delta) {
	float fraction = QUEUE_FRACTION;
	if (!STEP_FAN_OVERRIDE) {
		float exact = q5_float_add(q5_float_multiply(q5_int_to_float(delta), QUEUE_SCALE), fraction);
		delta = q5_float_to_int(exact);
		float whole = q5_int_to_float(delta);
		fraction = q5_float_subtract(exact, whole);
		QUEUE_FILAMENT = q5_float_add(q5_float_multiply(Q5_MM_PER_STEP(3), whole), QUEUE_FILAMENT);
	}
	QUEUE_FRACTION = fraction;
	return delta;
}

// Ties are resolved in E, Z, X, Y order.
static unsigned primary_axis(uintptr_t move) {
	int32_t x = MOVE_STEPS(move, 0), y = MOVE_STEPS(move, 1);
	int32_t z = MOVE_STEPS(move, 2), e = MOVE_STEPS(move, 3);
	if (y > x && y > z && y > e)
		return 1;
	if (x > z && x > e)
		return 0;
	return z > e ? 2 : 3;
}

static float line_length(unsigned axes, const float distance[5]) {
	float e = __builtin_fabsf(distance[3]);
	if (!(axes & 0x70))
		return e;
	float square = q5_float_add(queue_square(distance[1]), queue_square(distance[0]));
	if (axes & 0x40)
		square = q5_float_add(queue_square(distance[2]), square);
	return queue_max(q5_sqrt_single(square), e);
}

static void cartesian_line(int check, uint8_t optimize, float tower_distance) {
	queue_wait_space();
	int warm = !STEP_COUNT && !QUEUE_COOLDOWN && optimize;
	if (warm)
		queue_warmup(STEP_GEOMETRY == 1 ? 3 : 4, 0);

	uintptr_t move = queue_slot(STEP_TAIL);
	MOVE_FLAGS(move) = check ? 16 : 0;
	Q5_U32(move) = optimize ? 0 : 2;
	Q5_U32(move + 0x10) = 0;
	CURRENT_CORRECTION = 0;
	float distance[5];
	for (unsigned i = 0; i < 4; ++i) {
		int32_t delta = (int32_t)(Q5_DESTINATION(i) - (uint32_t)Q5_PLANNED(i));
		Q5_U8(move + 8) = STEP_FAN_IDLE;
		if (i == 3)
			delta = scale_extrusion(delta);
		if (delta >= 0)
			Q5_U32(move + 0x10) |= 1u << i;
		uint32_t steps = delta < 0 ? 0u - (uint32_t)delta : (uint32_t)delta;
		MOVE_STEPS(move, i) = steps;
		distance[i] = q5_float_multiply(q5_int_to_float((int32_t)steps), Q5_MM_PER_STEP(i));
		if (steps)
			Q5_U32(move + 0x10) |= 0x10u << i;
		Q5_PLANNED(i) = (int32_t)Q5_DESTINATION(i);
	}
	if (!(MOVE_DIR(move) & 0xf0)) {
		if (warm)
			queue_drop_warmup();
		return;
	}
	unsigned axis = primary_axis(move);
	MOVE_AXIS(move) = axis;
	MOVE_LEFT(move) = MOVE_STEPS(move, axis);
	MOVE_DISTANCE(move) = line_length(MOVE_DIR(move), distance);
	distance[4] = tower_distance;
	queue_finish(move, distance, axis, optimize);
}

// With a mismatched delta geometry and Cartesian queue selection, the
// stock routines use an uninitialized fifth distance. Read that exact
// input word from the entry stack, before calling any other routine.
static inline float old_distance(uintptr_t entry_sp, unsigned offset) {
	return STEP_GEOMETRY == 3 ? Q5_F32(entry_sp - offset) : 0.0f;
}

static void corrected_line(int check, int optimize, float tower_distance) {
	int32_t correction = q5_z_correction((const Q5Correction *)Q5_MOTION,
		Q5_DESTINATION(0), Q5_DESTINATION(1), Q5_DESTINATION(2));
	CURRENT_CORRECTION = correction;
	Q5_DESTINATION(2) += (uint32_t)correction;
	cartesian_line(check, optimize, tower_distance);
}

// 0x1ca24. The adjustment changes the destination itself.
void q5_corrected_move(int check_endstops, int optimize) {
	float tower = old_distance(ENTRY_SP, 64);
	corrected_line(check_endstops, optimize, tower);
}

static void split_line(int check, uint8_t optimize, float tower_distance) {
	uint32_t start[4], delta[4];
	for (unsigned i = 0; i < 4; ++i) {
		start[i] = (uint32_t)Q5_PLANNED(i);
		delta[i] = Q5_DESTINATION(i) - start[i];
	}
	float x = q5_float_multiply(q5_int_to_float((int32_t)delta[0]), Q5_MM_PER_STEP(0));
	float y = q5_float_multiply(q5_int_to_float((int32_t)delta[1]), Q5_MM_PER_STEP(1));
	float square = q5_float_add(queue_square(y), queue_square(x));
	if (square < 100.0f) {
		corrected_line(check, optimize, tower_distance);
		return;
	}
	// The stock code truncates to integer millimeters before rounding up.
	uint32_t whole = (uint32_t)q5_float_to_int(q5_sqrt_single(square));
	int32_t parts = (int32_t)(whole + 9) / 10;
	for (int32_t part = 1; part <= parts; ++part) {
		for (unsigned i = 0; i < 4; ++i) {
			int32_t product = (int32_t)(delta[i] * (uint32_t)part);
			Q5_DESTINATION(i) = start[i] + (uint32_t)(product / parts);
		}
		corrected_line(check, optimize, tower_distance);
	}
}

static __attribute__((noinline)) void survey_line(int check, int optimize, float tower_distance, float nested_distance) {
	q5_clamp_destination();
	Q5_MOTION_FLAGS &= 0xfe;
	if (Q5_U8(Q5_MOTION + 0x28) && (int32_t)Q5_DESTINATION(2) < Q5_I32(Q5_MOTION + 0x24)
			&& !(Q5_MOTION_FLAGS & 64) && !(Q5_U8(Q5_MOTION + 0x10e) & 64))
		split_line(check, optimize, nested_distance);
	else
		cartesian_line(check, optimize, tower_distance);
}

// 0x1d3c0. The direct and nested original frames have different sizes.
void q5_survey_move(int check_endstops, int optimize) {
	uintptr_t sp = ENTRY_SP;
	survey_line(check_endstops, optimize, old_distance(sp, 72), old_distance(sp, 96 + 64));
}
