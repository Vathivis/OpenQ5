#include "survey.h"
#include "config.h"
#include "numbers.h"
#include "probe.h"
#include "report.h"
#include "settings.h"
#include "single.h"
#include "single_runtime.h"
#include "state.h"
#include "travel.h"

static int32_t sample(unsigned index) {
	int32_t value;
	__builtin_memcpy(&value, (const void *)(Q5_MIRROR + Q5_MESH_OFFSET + 4*index), sizeof(value));
	return value;
}

// For the circular bed, extrapolate along each edge and average the two
// estimates. The original wraps the sum in 32 bits before halving it.
static void corner(unsigned target, unsigned a, unsigned b, unsigned c, unsigned d) {
	uint32_t twice = 2u*((uint32_t)sample(a) + sample(b)) - sample(c) - sample(d);
	q5_store_mesh_cell((int32_t)twice / 2, target);
}

static void report(const Q5Correction *grid) {
	q5_info_line("Distortion correction matrix:");
	for (int row = 4; row >= 0; --row) {
		q5_label_int("", sample(5*row));
		for (unsigned col = 1; col < 4; ++col)
			q5_label_int(", ", sample(5*row + col));
		q5_label_int_line(", ", sample(5*row + 4));
	}
	q5_mesh_list(grid);
}

static float coordinate(int32_t origin, int32_t spacing, unsigned index, unsigned axis) {
	int32_t steps = (int32_t)((uint32_t)origin + index*spacing);
	return q5_float_multiply(q5_int_to_float(steps), Q5_MM_PER_STEP(axis));
}

static float origin_adjustment(void) {
	if ((int8_t)Q5_U8(Q5_CONFIG + 0x7e) >= 0)
		return 0;
	float steps = q5_float_multiply(Q5_STEPS_PER_MM(2), Q5_F32(Q5_MOTION + 0x12c));
	return q5_int_to_float(q5_float_to_int(q5_float_add(steps, 0)));
}

// 0x19cd4. Probe the highest Y row first. Each successful point goes
// directly to EEPROM. A failure keeps those cells and leaves correction off.
int q5_survey(Q5Correction *grid) {
	float lift = Q5_F32(Q5_MIRROR + 0x328);
	float z = q5_float_add(5, lift > 0 && q5_float_class(lift) != Q5_NAN ? lift : 0);
	q5_correction_disable(grid, 0);
	float adjustment = origin_adjustment();
	q5_probe_start(1);
	for (int row = 4; row >= 0; --row) {
		for (unsigned col = 0; col < 5; ++col) {
			int delta = Q5_U8(Q5_CONFIG + 4) == 3;
			if (delta && (col == 0 || col == 4) && (row == 0 || row == 4))
				continue;
			int32_t origin = (int32_t)(0u - (uint32_t)grid->radius);
			float x = coordinate(delta ? origin : grid->x_origin,
				delta ? grid->delta_spacing : grid->x_spacing, col, 0);
			float y = coordinate(delta ? origin : grid->y_origin,
				delta ? grid->delta_spacing : grid->y_spacing, row, 1);
			q5_move_to_real(x, y, z, Q5_UNCHANGED, Q5_F32(Q5_MIRROR + 0x348), 1);
			float measured = q5_probe_measure(0, 0, 1, 1);
			if (q5_float_equal(measured, -888)) {
				q5_error_line("Stopping distortion measurement due to errors.");
				q5_probe_end();
				return 0;
			}
			float error = q5_float_multiply(q5_float_subtract(z, measured), Q5_STEPS_PER_MM(2));
			float rounded = q5_floor_float(q5_float_add(error, 0.5f));
			q5_store_mesh_cell(q5_float_to_int(q5_float_add(adjustment, rounded)), 5*row + col);
		}
	}
	q5_probe_end();
	if (Q5_U8(Q5_CONFIG + 4) == 3) {
		corner(0, 1, 5, 2, 10);
		corner(20, 21, 15, 22, 10);
		corner(4, 3, 9, 2, 14);
		corner(24, 23, 19, 22, 14);
	}
	q5_settings_store(0);
	report(grid);
	q5_correction_enable(grid, 1);
	return 1;
}

// 0x1973e
int q5_survey_entry(void) {
	return q5_survey((Q5Correction *)Q5_MOTION);
}
