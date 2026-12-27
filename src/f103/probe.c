#include "probe.h"
#include "command.h"
#include "correction.h"
#include "limits.h"
#include "numbers.h"
#include "report.h"
#include "single.h"
#include "single_runtime.h"
#include "state.h"
#include "thermal_periodic.h"
#include "thermal_targets_io.h"
#include "travel.h"

#define LEFT Q5_I32(Q5_MOTION + 0x168)
#define TOWER(i) Q5_U32(Q5_MOTION + 0xc8 + 4*(i))
#define CONTACT_Z Q5_U32(Q5_MOTION + 0x104)
#define DELTA Q5_U8(Q5_DERIVED + 0x7e)
#define PROBE_OFFSET(i) Q5_F32(Q5_MIRROR + 0x320 + 4*(i))
#define PROBE_FEED Q5_F32(Q5_MIRROR + 0x32c)
#define TRAVEL_FEED Q5_F32(Q5_MIRROR + 0x348)
#define CORRECTION Q5_U8(Q5_MOTION + 0x28)
#define POINT Q5_U8(0x2000cda9)

static int32_t offset_steps(unsigned axis, float before) {
	float change = q5_float_subtract(Q5_OFFSET(axis), before);
	return q5_float_to_int(q5_float_multiply(change, Q5_STEPS_PER_MM(axis)));
}

// 0x33f74. The stock start and end scripts are both empty strings.
// The approach height uses a final double-precision addition of 0.1.
void q5_probe_start(int script) {
	float old_y = Q5_OFFSET(1), old_x = Q5_OFFSET(0);
	if (script)
		q5_ascii_command("");
	float lift = PROBE_OFFSET(2);
	if (!(lift > 0) || q5_float_class(lift) == Q5_NAN)
		lift = 0;
	double approach = q5_float_to_double(q5_float_add(5, lift));
	float z = q5_double_to_float(q5_double_add(approach, 0.1));
	if (z < Q5_CURRENT(2))
		q5_move_to(Q5_UNCHANGED, Q5_UNCHANGED, z, Q5_UNCHANGED, Q5_F32(Q5_MOTION + 0xc4));
	Q5_OFFSET(2) = 0;
	Q5_OFFSET(0) = -PROBE_OFFSET(0);
	Q5_OFFSET(1) = -PROBE_OFFSET(1);
	q5_probe_move(offset_steps(0, old_x), offset_steps(1, old_y), 0, 0, TRAVEL_FEED, 1, 0, 1);
}

// 0x3404a. Restore the offsets of the active extruder in millimeters.
void q5_probe_end(void) {
	float old[] = {Q5_OFFSET(0), Q5_OFFSET(1), Q5_OFFSET(2)};
	q5_ascii_command("");
	uintptr_t tool = Q5_U32(Q5_HEATERS + 0x24);
	if (tool) {
		for (unsigned i = 0; i < 3; ++i) {
			int32_t steps = (int32_t)(0u - Q5_U32(tool + 4 + 4*i));
			Q5_OFFSET(i) = q5_float_multiply(q5_int_to_float(steps), Q5_MM_PER_STEP(i));
		}
	}
	q5_probe_move(offset_steps(0, old[0]), offset_steps(1, old[1]), offset_steps(2, old[2]),
		0, TRAVEL_FEED, 1, 0, 1);
}

static int triggered(void) {
	return Q5_PROBE_ENABLED == 1 && (Q5_STABLE & 128);
}

static float failure(const char *text) {
	q5_error_line(text);
	return -888;
}

static void vertical(uint32_t steps) {
	q5_probe_move(0, 0, (int32_t)steps, 0, PROBE_FEED, 1, 1, 1);
}

static int32_t probe_axis(unsigned i) {
	float offset = q5_float_multiply(Q5_STEPS_PER_MM(i), PROBE_OFFSET(i));
	return q5_float_to_int(q5_float_add(offset, q5_int_to_float(Q5_PLANNED(i))));
}

static void save_point(float result) {
	if (Q5_U8(0x2000cda8) != 1)
		return;
	Q5_F32(0x2000cd94 + 4*POINT) = result;
	++POINT;
	Q5_U8(0x2000cdab) = 1;
	if (POINT == 4) {
		POINT = 0;
		Q5_U8(0x2000cdaa) = 1;
	}
}

// 0x34120. The contact interrupt supplies a remainder in steps.
// The delta path instead measures the difference in tower Z.
float q5_probe_measure(int first, uint8_t last, uint8_t count, int script) {
	if (first)
		q5_probe_start(script);
	q5_wait_motion();
	int32_t lift = q5_float_to_int(q5_float_multiply(1.5f, Q5_STEPS_PER_MM(2)));
	uint32_t start = (uint32_t)Q5_PLANNED(2);
	if (DELTA == 1)
		CONTACT_Z = TOWER(2);
	q5_sample_endstops();
	q5_sample_endstops();
	if (triggered())
		return failure("z-probe triggered before starting probing.");
	uint32_t sum = 0;
	// Stock sign-extends the loop counter. Callers must supply at most 127 samples.
	for (int8_t i = 0; i < count; ++i) {
		LEFT = -1;
		Q5_MOTION_FLAGS |= 0x40;
		vertical(2u * (Q5_MIN_STEPS(2) - Q5_MAX_STEPS(2)));
		if (LEFT < 0)
			return failure("Z-probe failed");
		Q5_MOTION_FLAGS &= 0xbf;
		if (DELTA == 1)
			LEFT = (int32_t)(CONTACT_Z - TOWER(2));
		uint32_t left = (uint32_t)LEFT;
		if (Q5_U8(Q5_CONFIG + 4) == 3)
			for (unsigned j = 0; j < 3; ++j)
				TOWER(j) += left;
		Q5_PLANNED(2) = (int32_t)((uint32_t)Q5_PLANNED(2) + left);
		sum += start - (uint32_t)Q5_PLANNED(2);
		if (i + 1 < count) {
			vertical((uint32_t)lift);
			if (triggered())
				return failure("z-probe did not untrigger on repetitive measurement - maybe you need to increase distance!");
		}
	}
	float height = q5_float_multiply(q5_int_to_float((int32_t)sum), Q5_MM_PER_STEP(2));
	height = q5_float_add(q5_float_divide(height, q5_uint_to_float(count)), PROBE_OFFSET(2));
	float adjustment = 0;
	if (CORRECTION) {
		int32_t steps = q5_z_correction((const Q5Correction *)Q5_MOTION, probe_axis(0), probe_axis(1), 0);
		adjustment = q5_float_multiply(q5_int_to_float(steps), Q5_MM_PER_STEP(2));
		height = q5_float_add(height, adjustment);
	}
	float result = q5_float_add(q5_probe_result(Q5_CURRENT(0), Q5_CURRENT(1)), height);
	q5_report_prefix("Z-probe:", result, 2);
	q5_report_prefix(" X:", Q5_CURRENT(0), 2);
	if (CORRECTION) {
		q5_report_prefix(" Y:", Q5_CURRENT(1), 2);
		q5_report_suffix(" zCorr:", adjustment, 2);
	} else {
		q5_report_suffix(" Y:", Q5_CURRENT(1), 2);
	}
	vertical(start - (uint32_t)Q5_PLANNED(2));
	if (triggered())
		return failure("z-probe did not untrigger after going back to start position.");
	if (last)
		q5_probe_end();
	save_point(result);
	return result;
}
