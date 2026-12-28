#include "sd_homing.h"
#include "sd_home_xyz.h"
#include "correction.h"
#include "position.h"
#include "report.h"
#include "services.h"
#include "thermal_periodic.h"
#include "thermal_targets.h"

#define ORDER ((int8_t)Q5_U8(Q5_CONFIG + 0x7b))
#define DELTA (Q5_U8(Q5_CONFIG + 4) == 3)
#define HOTEND(i) (Q5_EXTRUDERS + Q5_EXTRUDER_BYTES*(i))
#define CARRY (1u << 29)
#define ZERO (1u << 30)

static void seek_axis(unsigned axis, int delta) {
	if (axis == 2) {
		if (delta)
			q5_home_delta();
		else
			q5_home_z();
	} else if (delta) {
		Q5_DESTINATION(axis) = 0;
		if (!q5_delta_queue(1, 0, 0))
			q5_warning_line(axis == 0 ? "homeXAxis / queueDeltaMove returns error" :
				"homeYAxis / queueDeltaMove returns error");
	} else if (axis == 0) {
		q5_home_x();
	} else {
		q5_home_y();
	}
}

static float home_coordinate(unsigned axis) {
	float base = Q5_F32(Q5_MOTION + 0x198 + 8*axis);
	if (Q5_HOME_DIR(axis) < 0)
		return base;
	float far = q5_float_add(Q5_F32(Q5_MOTION + 0x194 + 8*axis), base);
	return axis == 2 ? q5_float_subtract(far, Q5_F32(Q5_MOTION + 0x12c)) : far;
}

static float nonnegative(float value) {
	return q5_float_compare_flags(value, 0) & CARRY ? value : 0;
}

static void prepare_tools(const float *saved, int count) {
	q5_wait_motion();
	for (int i = 0; i < count; ++i)
		q5_set_hotend_target(nonnegative(saved[i]), i, 0, 0);
	for (int i = 0; i < count; ++i) {
		float current = Q5_F32(HOTEND(i) + 0x38);
		if (!(q5_float_compare_flags(current, 0) & CARRY))
			q5_set_hotend_target(nonnegative(saved[i]), i, 0, 1);
	}
}

static void restore_tools(const float *saved, int count) {
	for (int i = 0; i < count; ++i)
		q5_set_hotend_target(saved[i], i, 0, 0);
	for (int i = 0; i < count; ++i) {
		// 0x42200001 is the next float above 40. An unordered comparison
		// leaves carry set and zero clear, so it does not request a wait.
		uint32_t flags = q5_float_reverse_flags(saved[i], 0x1.400002p+5f);
		q5_set_hotend_target(saved[i], i, 0, !(flags & CARRY) || (flags & ZERO));
	}
}

static void lift(unsigned feed_axis) {
	q5_move_to_real(Q5_UNCHANGED, Q5_UNCHANGED, 20, Q5_UNCHANGED, Q5_HOME_FEED(feed_axis), 1);
}

static void home_with_targets(const int selected[3], float destination[3]) {
	// Six extruder records precede the bed. The original reserves six
	// target words on the stack before its saved X and Y arguments.
	enum { TOOLS = (Q5_BED - Q5_EXTRUDERS) / Q5_EXTRUDER_BYTES };
	float saved[TOOLS];
	int count = (int8_t)Q5_U8(Q5_CONFIG + 0x74);
	if (count > TOOLS)
		count = TOOLS;
	for (int i = 0; i < count; ++i)
		saved[i] = Q5_F32(HOTEND(i) + 0x3c);
	if (selected[2]) {
		if (ORDER == 7) {
			seek_axis(2, DELTA);
			lift(2);
		}
		prepare_tools(saved, count);
	}
	for (unsigned i = 0; i < 2; ++i) {
		if (selected[i]) {
			seek_axis(i, DELTA);
			destination[i] = home_coordinate(i);
		}
	}
	if (!selected[2])
		return;
	seek_axis(2, DELTA);
	if (Q5_HOME_DIR(2) < 0 && Q5_U8(Q5_MOTION + 0x28)) {
		int32_t z = Q5_PLANNED(2);
		int32_t correction = q5_z_correction((const Q5Correction *)Q5_MOTION,
			Q5_PLANNED(0), Q5_PLANNED(1), z);
		Q5_I32(Q5_MOTION + 0x11c) = correction;
		Q5_PLANNED(2) = (int32_t)((uint32_t)z + correction);
	}
	destination[2] = home_coordinate(2);
	lift(0);
	restore_tools(saved, count);
}

// 0x17e88. Orders 1 to 6 select the six permutations. Orders 7 and 8
// suspend the target sequence around Z homing. Other values skip the seek.
void q5_home_cartesian(int x, int y, int z) {
	static const uint8_t order[6][3] = {
		{0, 1, 2}, {0, 2, 1}, {1, 0, 2}, {1, 2, 0}, {2, 0, 1}, {2, 1, 0}
	};
	int selected[] = {(uint8_t)x, (uint8_t)y, z};
	float destination[] = {Q5_CURRENT(0), Q5_CURRENT(1), Q5_CURRENT(2)};
	Q5_HOME_STATE |= 1;
	int value = ORDER;
	if (value >= 1 && value <= 6) {
		int delta = DELTA;
		for (unsigned i = 0; i < 3; ++i) {
			unsigned axis = order[value-1][i];
			if (selected[axis])
				seek_axis(axis, delta);
		}
	} else if (value == 7 || value == 8) {
		home_with_targets(selected, destination);
	}
	if (ORDER != 7)
		for (unsigned i = 0; i < 3; ++i)
			if (selected[i])
				destination[i] = home_coordinate(i);

	q5_update_current_position(1);
	q5_move_to_real(destination[0], destination[1], destination[2], Q5_UNCHANGED, Q5_HOME_FEED(0), 1);
	q5_update_current_position(0);
	Q5_LAST_MM(2) = Q5_CURRENT(2);
	Q5_LAST_MM(0) = Q5_CURRENT(0);
	Q5_LAST_MM(1) = Q5_CURRENT(1);
	q5_report_position("homeAxis ");
}
