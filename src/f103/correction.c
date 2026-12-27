/* Original Q5 5 by 5 map. All distances in Q5Correction are in steps. */
#include "correction.h"
#include "numbers.h"
#include "position.h"
#include "report.h"
#include "services.h"
#include "settings.h"
#include "state.h"

enum { SAVED_ENABLE = 0x3dc };

static int32_t sample(unsigned index) {
	struct __attribute__((packed)) Cell { int32_t z; };
	uintptr_t address = Q5_MIRROR + Q5_MESH_OFFSET + 4*index;
	return ((const volatile struct Cell *)address)->z;
}

static void set_enabled(Q5Correction *grid, uint16_t value, int persist) {
	grid->enabled = value;
	// Compare just the low byte. The write covers the complete halfword.
	if (persist && Q5_U8(Q5_MIRROR + SAVED_ENABLE) != value) {
		q5_nv_write(SAVED_ENABLE, &value, 2);
		Q5_U16(Q5_MIRROR + SAVED_ENABLE) = value;
		q5_refresh_checksum();
	}
}

void q5_correction_report(const Q5Correction *grid) {
	q5_output(grid->enabled ? "Z correction enabled" : "Z correction disabled");
}

void q5_correction_enable(Q5Correction *grid, int persist) {
	set_enabled(grid, 1, persist);
	q5_correction_report(grid);
}

void q5_correction_disable(Q5Correction *grid, int persist) {
	set_enabled(grid, 0, persist);
	if (Q5_U8(Q5_CONFIG + 4) != 3)
		Q5_I32(Q5_MOTION + 0x11c) = 0;
	q5_update_current_position(0);
	q5_correction_report(grid);
}

static int index_of(int coordinate, int spacing, int last) {
	if (coordinate <= 0 || !spacing)
		return 0;
	int index = coordinate / spacing;
	return index > last ? last : index;
}

static int interpolate(int left, int right, int distance, int pitch) {
	// Preserve the low word of the original MUL before the signed division.
	int32_t product = (int32_t)(((uint32_t)right - left) * (uint32_t)distance);
	int32_t delta = pitch ? product / pitch : 0;
	return (int32_t)((uint32_t)left + delta);
}

int32_t q5_z_correction(const Q5Correction *grid, int32_t x, int32_t y, int32_t z) {
	if (!grid->enabled || z > grid->fade_end || (Q5_MOTION_FLAGS & 64))
		return 0;
	int dx, dy;
	if (Q5_U8(Q5_CONFIG + 4) == 3) {
		dx = dy = grid->delta_spacing;
		x += grid->radius;
		y += grid->radius;
	} else {
		dx = grid->x_spacing;
		dy = grid->y_spacing;
		x -= grid->x_origin;
		y -= grid->y_origin;
	}
	// Clamp the cell index only. Outside the mesh the distances extrapolate.
	int col = index_of(x, dx, 3), row = index_of(y, dy, 3);
	unsigned cell = row * 5 + col;
	x -= col * dx;
	y -= row * dy;
	int lower = interpolate(sample(cell), sample(cell+1), x, dx);
	int upper = interpolate(sample(cell+5), sample(cell+6), x, dx);
	int steps = interpolate(lower, upper, y, dy);
	if (z <= grid->fade_start || z < 1)
		return steps;
	return q5_float_to_int((float)steps * (grid->fade_end - z) / (grid->fade_end - grid->fade_start));
}

static int nearest(float steps, int pitch) {
	int index = q5_float_to_int((steps + (pitch / 2)) / pitch);
	return index < 0 ? 0 : index > 4 ? 4 : index;
}

void q5_mesh_edit(const Q5Correction *grid, float x, float y, float adjustment) {
	float scale = Q5_STEPS_PER_MM(2);
	int col, row;
	if (Q5_U8(Q5_CONFIG + 4) == 3) {
		col = nearest(x * scale + grid->radius, grid->delta_spacing);
		row = nearest(y * scale + grid->radius, grid->delta_spacing);
	} else {
		col = nearest(x * Q5_STEPS_PER_MM(0) - grid->x_origin, grid->x_spacing);
		row = nearest(y * Q5_STEPS_PER_MM(1) - grid->y_origin, grid->y_spacing);
	}
	unsigned index = col + 5 * row;
	q5_store_mesh_cell(q5_float_to_int(adjustment * scale + (float)sample(index)), index);
}

void q5_mesh_list(const Q5Correction *grid) {
	for (int col = 0; col < 5; ++col) {
		for (int row = 0; row < 5; ++row) {
			float scale = Q5_MM_PER_STEP(2);
			float x, y;
			if (Q5_U8(Q5_CONFIG + 4) == 3) {
				x = (col * grid->delta_spacing - grid->radius) * scale;
				y = (row * grid->delta_spacing - grid->radius) * scale;
			} else {
				x = (grid->x_origin + col * grid->x_spacing) * Q5_MM_PER_STEP(0);
				y = (grid->y_origin + row * grid->y_spacing) * Q5_MM_PER_STEP(1);
			}
			q5_report_prefix("G33 X", x, 2);
			q5_report_prefix(" Y", y, 2);
			q5_report_suffix(" Z", sample(col + 5*row) * scale, 3);
		}
	}
}
