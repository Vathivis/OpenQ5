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

// At 0x19988 the first test is signed. The later row tests use unsigned
// differences. A point above 24 can retain the caller's column and row.
static void select_cell(unsigned point, int32_t *col, int32_t *row) {
	if ((int32_t)point < 5) {
		*col = (int32_t)point;
		*row = 4;
	} else if (point < 25) {
		*col = point % 5;
		*row = 4 - point / 5;
	}
}

// 0x19958. Only geometry 3 computes X and Y. The panel has no source
// for missing coordinates, so a call without the required inputs stops.
void q5_level_visit(uintptr_t grid, unsigned point, const Q5LevelInputs *inputs) {
	int delta = Q5_U8(Q5_CONFIG + 4) == 3;
	if (!inputs && (!delta || point >= 25))
		return;
	float lift = Q5_F32(Q5_MIRROR + 0x328);
	if (q5_float_reverse_flags(lift, 0) & 0x20000000u)
		lift = 0;
	float z = q5_float_add(5, lift);

	// Numbering runs left to right, from the highest row down. The last
	// corner retains its coordinates when the search reaches the end.
	int32_t col = inputs ? inputs->col : 0;
	int32_t row = inputs ? inputs->row : 0;
	select_cell(point, &col, &row);
	while (delta && (col == 0 || col == 4) && (row == 0 || row == 4)) {
		point = (uint8_t)(point + 1);
		select_cell(point, &col, &row);
		if (point >= 26)
			break;
	}
	Q5_F32(grid) = q5_int_to_float(col);
	Q5_F32(grid + 4) = q5_int_to_float(row);
	float x, y;
	if (delta) {
		uint32_t pitch = Q5_U32(grid + 8);
		uint32_t origin = Q5_U32(grid + 12);
		x = grid_position(pitch, origin, col, 0);
		y = grid_position(pitch, origin, row, 1);
	} else {
		x = inputs->x;
		y = inputs->y;
	}

	q5_move_to_real(x, y, z, Q5_UNCHANGED, Q5_F32(Q5_MIRROR + 0x348), 1);
	q5_wait_motion();
	q5_move_to_real(x, y, 0, Q5_UNCHANGED, Q5_F32(Q5_MIRROR + 0x32c), 1);
}

// 0x19344. Narrow to a byte and tail-call the visitor with the motion grid.
void q5_level_point(int point, const Q5LevelInputs *inputs) {
	q5_level_visit(Q5_MOTION, (uint8_t)point, inputs);
}
