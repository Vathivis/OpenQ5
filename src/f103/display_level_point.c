#include "display_level_point.h"
#include "numbers.h"
#include "services.h"
#include "single.h"
#include "single_runtime.h"
#include "state.h"
#include "travel.h"

static float grid_position(unsigned pitch, unsigned origin, unsigned cell, unsigned axis) {
	int32_t steps = pitch * cell - origin;
	return q5_float_multiply(q5_int_to_float(steps), Q5_MM_PER_STEP(axis));
}

// 0x19958. Only geometry 3 computes X and Y here. Other configurations
// retain R11 and R4, represented by the last two arguments.
void q5_level_visit(uintptr_t grid, unsigned point, float x, float y) {
	if (point >= 25)
		return;
	float lift = Q5_F32(Q5_MIRROR + 0x328);
	if (q5_float_reverse_flags(lift, 0) & 0x20000000u)
		lift = 0;
	float z = q5_float_add(5, lift);

	// Numbering runs left to right, from the highest row down. The last
	// corner retains its coordinates when the search reaches the end.
	int delta = Q5_U8(Q5_CONFIG + 4) == 3;
	if (delta && (point == 0 || point == 4 || point == 20))
		++point;
	unsigned col = point % 5, row = 4 - point / 5;
	Q5_F32(grid) = q5_int_to_float(col);
	Q5_F32(grid + 4) = q5_int_to_float(row);
	if (delta) {
		uint32_t pitch = Q5_U32(grid + 8);
		uint32_t origin = Q5_U32(grid + 12);
		x = grid_position(pitch, origin, col, 0);
		y = grid_position(pitch, origin, row, 1);
	}

	q5_move_to_real(x, y, z, Q5_UNCHANGED, Q5_F32(Q5_MIRROR + 0x348), 1);
	q5_wait_motion();
	q5_move_to_real(x, y, 0, Q5_UNCHANGED, Q5_F32(Q5_MIRROR + 0x32c), 1);
}

// 0x19344. The panel passes an eight-bit point. Only the delta machine
// supplies both physical coordinates independently of the caller's registers.
void q5_level_point(int point) {
	if (Q5_U8(Q5_CONFIG + 4) == 3)
		q5_level_visit(Q5_MOTION, (uint8_t)point, 0, 0);
}
