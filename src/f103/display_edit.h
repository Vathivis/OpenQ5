#ifndef OPENQ5_DISPLAY_EDIT_H
#define OPENQ5_DISPLAY_EDIT_H

#include "kinematics.h"
#include "numbers.h"
#include "numeric_arithmetic.h"
#include "registers.h"
#include "single.h"
#include "travel.h"

enum {
	TOOL = 0x20001748, STEPS = 0x20001f44, FEED = 0x20001fc4, JOG_FEED = 0x20001fd4,
	MACHINE = 0x2000a448, TOOL_MAX = MACHINE + 0x6c, BED_MAX = MACHINE + 0x70
};

static int bounded(int n, int low, int high) {
	return n < low ? low : n > high ? high : n;
}

static void edit_whole(uintptr_t field, int delta, unsigned scale, int low, int high) {
	float old = Q5_F32(field);
	unsigned step = scale * (unsigned)delta;
	// Stock checks the minimum before adding the step as well as after.
	if (delta < 0 && old < q5_int_to_float((int)(low - step))) {
		Q5_F32(field) = q5_int_to_float(low);
		return;
	}
	float value = q5_float_add(q5_int_to_float((int)step), old);
	if (value < q5_int_to_float(low))
		value = q5_int_to_float(low);
	if (value > q5_int_to_float(high))
		value = q5_int_to_float(high);
	Q5_F32(field) = value;
}

static void edit_decimal(uintptr_t field, int delta, double scale, double low, float high) {
	double old = q5_float_to_double(Q5_F32(field));
	double step = q5_double_multiply(q5_int_to_double(delta), scale);
	float minimum = q5_double_to_float(low);
	if (delta < 0 && old < q5_double_subtract(low, step)) {
		Q5_F32(field) = minimum;
		return;
	}
	float value = q5_double_to_float(q5_double_add(old, step));
	Q5_F32(field) = value < minimum ? minimum : value > high ? high : value;
}

static void edit_axis(int action, int delta) {
	int is_delta = Q5_U8(MACHINE + 4) == 3;
	if (action <= 1037) {
		uintptr_t group = action <= 1034 ? 0x20001f64 : 0x20001f74;
		int axis = (action - 1032) % 3;
		int fine = !is_delta && (action == 1033 || action == 1037);
		edit_whole(group + 4 * axis, delta, fine ? 1 : 100, 0, 10000);
		q5_update_kinematics();
	} else if (action == 1038) {
		edit_decimal(0x200020d0, delta, 0.1, 1, 99.9f);
	} else if (action == 1039) {
		if (!is_delta)
			edit_decimal(0x200020d4, delta, 0.1, 0.1, 99.9f);
	} else if (action <= 1046) {
		uintptr_t group = action <= 1043 ? JOG_FEED : FEED;
		int axis = (action - 1041) % 3;
		edit_whole(group + 4 * axis, delta, 1, action <= 1042 ? 5 : 1, 1000);
	} else {
		edit_decimal(STEPS + 4 * (action - 1047), delta, 0.1, 0, 999);
		q5_update_kinematics();
	}
}

static void edit_small(uintptr_t field, int delta) {
	unsigned old = Q5_U8(field);
	uint8_t value = old + (unsigned)delta;
	if ((delta < 0 && (int)old < (int)(1u - delta)) || value == 0)
		value = 1;
	Q5_U8(field) = value;
}

static void edit_short(uintptr_t field, int delta, int low, int high) {
	int old = (int16_t)Q5_U16(field);
	int value = (int16_t)(old + (unsigned)delta);
	// The minimum of 100 uses a wrapping 32-bit reverse subtraction.
	// The zero-based fields instead test the flags of a signed addition.
	int below = low ? old < (int)((unsigned)low - delta) : (int64_t)old + delta < 0;
	if ((delta < 0 && below) || value < low)
		value = low;
	else if (low == 100) {
		if (Q5_F32(TOOL_MAX) < q5_int_to_float(value))
			value = q5_float_to_int(Q5_F32(TOOL_MAX));
	} else if (value > high) {
		value = high;
	}
	Q5_U16(field) = value;
}

static void edit_tool(int action, int delta) {
	uintptr_t tool = Q5_U32(TOOL);
	switch (action) {
	case 1058: case 1060:
		edit_decimal(tool + (action == 1058 ? 0x4c : 0x54), delta, 0.1, 0, 200);
		return;
	case 1059:
		edit_decimal(tool + 0x50, delta, 0.01, 0, 100);
		break;
	case 1061: case 1062: case 1071:
		edit_small(tool + (action == 1061 ? 0x49 : action == 1062 ? 0x48 : 0x58), delta);
		return;
	case 1063: case 1064: {
		uintptr_t field = tool + (action == 1063 ? 4 : 8);
		int value = (int)(Q5_U32(field) + (unsigned)delta);
		Q5_I32(field) = bounded(value, -99999, 99999);
		break;
	}
	case 1065:
		edit_whole(tool + 0x10, delta, 1, 1, 9999);
		break;
	case 1066:
		edit_whole(tool + 0x1c, delta, 10, 10, 99999);
		break;
	case 1067: case 1068:
		edit_whole(tool + (action == 1067 ? 0x18 : 0x20), delta, 1, 1, 999);
		break;
	case 1069: {
		int old = (int8_t)Q5_U8(tool + 0x33);
		int value = (int8_t)(old + (unsigned)delta);
		Q5_U8(tool + 0x33) = delta < 0 && (int64_t)old + delta < 0 ? 0 : bounded(value, 0, 3);
		return;
	}
	case 1070:
		edit_short(tool + 0x28, delta, 0, 999);
		return;
	case 1100:
		edit_short(tool + 0x2a, delta, 100, 0);
		return;
	case 1101:
		edit_short(tool + 0x2c, delta, 0, 99);
		return;
	default:
		return;
	}
	q5_select_extruder(Q5_U8(Q5_U32(TOOL)));
}

#endif
