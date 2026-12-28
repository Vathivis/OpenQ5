#include "display_dispatch_io.h"
#include "numbers.h"
#include "settings.h"
#include "single.h"
#include "single_runtime.h"
#include "state.h"

static unsigned mesh_index(float distance, int32_t pitch) {
	int index = q5_float_to_int(q5_float_divide(distance, q5_int_to_float(pitch)));
	if (index < 0)
		return 0;
	return index > 4 ? 4 : index;
}

static unsigned axis_index(unsigned axis, float coordinate) {
	uintptr_t grid = Q5_MOTION + 0x10 + 8 * axis;
	int32_t pitch = Q5_I32(grid);
	float steps = q5_float_multiply(Q5_STEPS_PER_MM(axis), coordinate);
	float delta = q5_float_subtract(steps, q5_int_to_float(Q5_I32(grid + 4)));
	return mesh_index(q5_float_add(q5_int_to_float(pitch / 2), delta), pitch);
}

// 0x195fc. The delta grid uses the Z scale on both horizontal axes.
void q5_level_record(float x, float y, float z) {
	unsigned col, row;
	if (Q5_U8(Q5_CONFIG + 4) == 3) {
		int32_t pitch = Q5_I32(Q5_MOTION + 8);
		float half = q5_int_to_float(pitch / 2);
		float origin = q5_int_to_float(Q5_I32(Q5_MOTION + 12));
		float dx = q5_float_add(q5_float_multiply(Q5_STEPS_PER_MM(2), x), origin);
		float dy = q5_float_add(q5_float_multiply(Q5_STEPS_PER_MM(2), y), origin);
		col = mesh_index(q5_float_add(dx, half), pitch);
		row = mesh_index(q5_float_add(dy, half), pitch);
	} else {
		col = axis_index(0, x);
		row = axis_index(1, y);
	}

	unsigned index = 5 * row + col;
	// Each stored step count starts at a halfword boundary.
	struct __attribute__((packed)) Cell { int32_t steps; };
	const volatile struct Cell *cells = (const volatile struct Cell *)(Q5_MIRROR + Q5_MESH_OFFSET);
	float previous = q5_int_to_float(cells[index].steps);
	float correction = q5_float_multiply(Q5_STEPS_PER_MM(2), z);
	q5_store_mesh_cell(q5_float_to_int(q5_float_add(correction, previous)), index);
}
