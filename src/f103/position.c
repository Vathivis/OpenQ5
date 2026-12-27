#include "position.h"
#include "numbers.h"
#include "single.h"
#include "state.h"
#include "report.h"

static volatile float *const rotation = (volatile float *)Q5_ROTATION;

// 0x3482c uses the columns of the stored basis. 0x348f0 uses its rows.
static void rotate(float x, float y, float z, volatile float *u, volatile float *v, volatile float *w, int inverse) {
	if (!(Q5_MOTION_FLAGS & 32)) {
		*u = x;
		*v = y;
		*w = z;
		return;
	}
	volatile float *output[] = {u, v, w};
	unsigned stride = inverse ? 1 : 3;
	for (unsigned i = 0; i < 3; ++i) {
		unsigned first = inverse ? i * 3 : i;
		// Preserve the sign and payload selected by the stock arithmetic.
		float vx = q5_float_multiply(rotation[first], x);
		float vy = q5_float_multiply(rotation[first + stride], y);
		float total = q5_float_add(vy, vx);
		float vz = q5_float_multiply(rotation[first + 2 * stride], z);
		*output[i] = q5_float_add(vz, total);
	}
}

void q5_apply_rotation(float x, float y, float z, volatile float *u, volatile float *v, volatile float *w) {
	rotate(x, y, z, u, v, w, 0);
}

void q5_undo_rotation(float x, float y, float z, volatile float *u, volatile float *v, volatile float *w) {
	rotate(x, y, z, u, v, w, 1);
}

void q5_reset_rotation(int silent) {
	rotation[0] = rotation[4] = rotation[8] = 1;
	rotation[5] = rotation[6] = rotation[7] = 0;
	rotation[1] = rotation[2] = rotation[3] = 0;
	if (!silent)
		q5_info_line("Autolevel matrix reset");
}

void q5_update_current_position(int sync_command) {
	int32_t z_steps = Q5_PLANNED(2);
	if (Q5_U8(Q5_DERIVED + 0x7e) != 1)
		z_steps = (int32_t)((uint32_t)z_steps - Q5_U32(Q5_MOTION + 0x11c));
	float x = q5_float_multiply(q5_int_to_float(Q5_PLANNED(0)), Q5_MM_PER_STEP(0));
	float y = q5_float_multiply(q5_int_to_float(Q5_PLANNED(1)), Q5_MM_PER_STEP(1));
	float z = q5_float_multiply(q5_int_to_float(z_steps), Q5_MM_PER_STEP(2));
	Q5_CURRENT(0) = x;
	Q5_CURRENT(1) = y;
	Q5_CURRENT(2) = z;
	q5_undo_rotation(x, y, z, &Q5_CURRENT(0), &Q5_CURRENT(1), &Q5_CURRENT(2));
	Q5_CURRENT(0) = q5_float_subtract(Q5_CURRENT(0), Q5_OFFSET(0));
	Q5_CURRENT(1) = q5_float_subtract(Q5_CURRENT(1), Q5_OFFSET(1));
	float z_offset = q5_float_add(Q5_F32(0x20001cd4), Q5_OFFSET(2));
	Q5_CURRENT(2) = q5_float_subtract(Q5_CURRENT(2), z_offset);
	if (sync_command)
		for (unsigned i = 0; i < 3; ++i)
			Q5_LAST_MM(i) = Q5_CURRENT(i);
}

void q5_set_g92_offsets(float x, float y, float z) {
	Q5_F32(Q5_MOTION + 0xf0) = x;
	Q5_F32(Q5_MOTION + 0xf4) = y;
	Q5_F32(Q5_MOTION + 0xf8) = z;
}

// 0x33e18. Only a change of state updates the Cartesian position.
void q5_set_autolevel(unsigned enabled) {
	uint8_t flags = Q5_MOTION_FLAGS;
	if (enabled == ((flags >> 5) & 1))
		return;
	Q5_MOTION_FLAGS = enabled ? flags | 32 : flags & ~32;
	q5_info_line(enabled ? "Autoleveling enabled" : "Autoleveling disabled");
	q5_update_current_position(0);
}
