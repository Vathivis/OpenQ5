#include "linear_move.h"
#include "numbers.h"
#include "numeric_arithmetic.h"
#include "position.h"
#include "services.h"
#include "single.h"
#include "state.h"
#include "tool_control.h"
#include "travel.h"

#define INCHES Q5_U8(Q5_MOTION + 0x108)
#define RELATIVE Q5_U8(Q5_MOTION + 0x10a)
#define RELATIVE_E Q5_U8(Q5_MOTION + 0x10b)
#define ACTIVE_TOOL Q5_U32(Q5_HEATERS + 0x24)
#define FLOW Q5_F32(Q5_MOTION + 0x128)
#define FEED Q5_F32(Q5_MOTION + 0x1ac)

static float millimeters(float value) {
	if (!INCHES)
		return value;
	return q5_double_to_float(q5_double_multiply(q5_float_to_double(value), 25.4));
}

static int32_t extruder_steps(float value) {
	// Multiply by the steps per mm first, then do the optional inch conversion.
	return q5_float_to_int(millimeters(q5_float_multiply(Q5_STEPS_PER_MM(3), value)));
}

static void coordinates(const Q5Command *command) {
	float request[] = {command->x, command->y, command->z};
	int relative = RELATIVE;
	for (unsigned i = 0; i < 3; ++i) {
		if (!(command->fields & (8u << i)))
			continue;
		float value = millimeters(request[i]);
		if (relative) {
			value = q5_float_add(Q5_LAST_MM(i), value);
			Q5_LAST_MM(i) = value;
			Q5_CURRENT(i) = value;
		} else {
			value = q5_float_subtract(value, Q5_F32(Q5_MOTION + 0xf0 + 4*i));
			Q5_CURRENT(i) = value;
			Q5_LAST_MM(i) = value;
		}
	}
	float x = q5_float_add(Q5_OFFSET(0), Q5_LAST_MM(0));
	float y = q5_float_add(Q5_OFFSET(1), Q5_LAST_MM(1));
	float z = q5_float_add(Q5_OFFSET(2), Q5_LAST_MM(2));
	float rotated[3];
	q5_apply_rotation(x, y, q5_float_add(z, Q5_F32(0x20001cd4)), rotated, rotated+1, rotated+2);
	for (unsigned i = 0; i < 3; ++i) {
		float steps = q5_float_multiply(Q5_STEPS_PER_MM(i), rotated[i]);
		Q5_DESTINATION(i) = q5_float_to_int(q5_floor_float(q5_float_add(steps, 0.5f)));
	}
}

static void extrusion(const Q5Command *command) {
	if (!(command->fields & 64) || (Q5_DEBUG & 8)) {
		Q5_DESTINATION(3) = Q5_PLANNED(3);
		return;
	}
	int32_t target = extruder_steps(command->e);
	float minimum = Q5_F32(Q5_CONFIG + 0x60);
	// The threshold for this command is the first binary32 value above 20.
	int cold = minimum >= 0x1.400002p+4f && Q5_F32(ACTIVE_TOOL + 0x38) < minimum &&
		!(Q5_U8(Q5_MOTION + 0x10d) & 128);
	if (RELATIVE || RELATIVE_E) {
		if (cold || q5_float_multiply(FLOW, __builtin_fabsf(command->e)) >= 0x1.f40002p+10f)
			target = 0;
		Q5_DESTINATION(3) = (uint32_t)target + (uint32_t)Q5_PLANNED(3);
	} else {
		int32_t steps = (int32_t)((uint32_t)target - (uint32_t)Q5_PLANNED(3));
		double length = q5_double_multiply(q5_float_to_double(FLOW), __builtin_fabs(q5_int_to_double(steps)));
		double limit = q5_float_to_double(q5_float_multiply(2000.0f, Q5_STEPS_PER_MM(3)));
		// Track rejected absolute E moves in the logical position.
		if (cold || limit < length)
			Q5_PLANNED(3) = target;
		Q5_DESTINATION(3) = target;
	}
}

// 0x15ea4. Return one when the caller must queue the prepared destination.
int q5_linear_move(Q5Command *command) {
	unsigned fields = command->fields;
	if ((fields & 0x78) == 64 && (Q5_U8(Q5_MOTION + 0x10e) & 2)) {
		float reference = (RELATIVE || RELATIVE_E) ? 0 : q5_int_to_float(extruder_steps(command->e));
		q5_firmware_retract(ACTIVE_TOOL, command->e < reference, 0);
		return 0;
	}
	coordinates(command);
	extrusion(command);
	if (fields & 0x100) {
		float scale = q5_int_to_float(Q5_I32(Q5_MOTION + 0x1b0));
		if (INCHES)
			FEED = q5_float_multiply(scale, q5_float_multiply(0x1.156efep-8f, command->f));
		else
			FEED = q5_float_multiply(q5_float_multiply(scale, command->f), 0x1.5d867cp-13f);
	}
	if (!q5_position_allowed(Q5_LAST_MM(0), Q5_LAST_MM(1), Q5_LAST_MM(2))) {
		Q5_PLANNED(3) = (int32_t)Q5_DESTINATION(3);
		return 0;
	}
	return (fields & 0x38) || ((fields & 64) && Q5_DESTINATION(3) != (uint32_t)Q5_PLANNED(3));
}

// 0x16c04. Save the four current coordinates and feed rate after draining motion.
void q5_save_coordinates(void) {
	q5_wait_motion();
	q5_update_current_position(0);
	for (unsigned i = 0; i < 3; ++i)
		Q5_F32(Q5_MOTION + 0x1d4 + 4*i) = Q5_CURRENT(i);
	Q5_F32(Q5_MOTION + 0x1e0) = q5_float_multiply(q5_int_to_float(Q5_PLANNED(3)), Q5_MM_PER_STEP(3));
	Q5_F32(Q5_MOTION + 0x1e4) = FEED;
}
