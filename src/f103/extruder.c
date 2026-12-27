#include "travel.h"
#include "command.h"
#include "numbers.h"
#include "position.h"
#include "report.h"
#include "services.h"
#include "state.h"

#define ACTIVE Q5_U32(Q5_HEATERS + 0x24)
#define FEED Q5_F32(Q5_MOTION + 0x1ac)
#define SPEED Q5_I32(Q5_MOTION + 0x1b0)
#define FLOW Q5_I32(Q5_MOTION + 0x1b4)
#define HOMED (Q5_U8(Q5_MOTION + 0x10d) & 1)

// 0x10eac. Scale the rate by the ratio of the two percentages.
void q5_set_speed(int percent) {
	if (percent < 25)
		percent = 25;
	if (percent > 500)
		percent = 500;
	float ratio = (float)percent / (float)SPEED;
	SPEED = percent;
	FEED = q5_float_multiply(ratio, FEED);
	q5_label_int_line("SpeedMultiply:", percent);
}

// 0x10f14. A positive filament diameter selects volumetric extrusion.
void q5_set_flow(int percent) {
	if (percent < 25)
		percent = 25;
	if (percent > 200)
		percent = 200;
	FLOW = percent;
	float diameter = Q5_F32(ACTIVE + 0x94);
	float scale = (float)percent * 0.01f;
	if (diameter > 0)
		scale = (4.0f * scale) / ((diameter * diameter) * 3.1415927f);
	Q5_F32(Q5_MOTION + 0x128) = scale;
	q5_label_int_line("FlowMultiply:", percent);
}

static float axis_offset(uintptr_t tool, unsigned axis) {
	uint32_t steps = Q5_U32(tool + 4 + 4*axis);
	return (float)(int32_t)(0u - steps) * Q5_MM_PER_STEP(axis);
}

static void install_tool(uintptr_t tool) {
	Q5_I32(ACTIVE + 0x24) = Q5_PLANNED(3);
	ACTIVE = tool;
	Q5_DESTINATION(3) = (uint32_t)Q5_PLANNED(3);
	float scale = Q5_F32(tool + 0x10);
	Q5_STEPS_PER_MM(3) = scale;
	Q5_MM_PER_STEP(3) = 1.0f / scale;
	Q5_F32(Q5_MOTION + 0xb8) = Q5_F32(tool + 0x18);
	float accel = Q5_F32(tool + 0x1c);
	Q5_F32(Q5_MOTION + 0x68) = accel;
	Q5_F32(Q5_MOTION + 0x58) = accel;
	uint32_t steps = q5_float_to_uint(scale * accel);
	Q5_U32(Q5_MOTION + 0x78) = steps;
	Q5_U32(Q5_MOTION + 0x88) = steps;
	if (Q5_U8(tool + 0x33) == 1) {
		float gain = Q5_F32(tool + 0x50);
		if (gain != 0) {
			Q5_F32(tool + 0x5c) = Q5_U8(tool + 0x48)*10.0f / gain;
			Q5_F32(tool + 0x60) = Q5_U8(tool + 0x49)*10.0f / gain;
		}
	}
	for (unsigned i = 0; i < 3; ++i)
		Q5_OFFSET(i) = axis_offset(tool, i);
	q5_set_flow(FLOW);
}

// 0x2f9d8. Tool coordinates are in steps. The scripts run only on a tool change.
void q5_select_extruder(unsigned index) {
	int count = (int8_t)Q5_U8(Q5_CONFIG + 0x74);
	if (count < 1)
		return;
	if ((int32_t)index >= count)
		index = 0;
	q5_label_int_line("SelectExtruder:", index);
	uintptr_t tool = Q5_EXTRUDERS + index * Q5_EXTRUDER_BYTES;
	if (HOMED && Q5_I32(tool + 12) < Q5_I32(ACTIVE + 12)) {
		Q5_OFFSET(2) = axis_offset(tool, 2);
		q5_move_to_real(Q5_UNCHANGED, Q5_UNCHANGED, Q5_UNCHANGED, Q5_UNCHANGED,
			Q5_F32(Q5_MOTION + 0xc4), 1);
		q5_wait_motion();
		q5_update_current_position(1);
	}
	int changed = 0;
	if ((int8_t)Q5_U8(Q5_CONFIG + 0x74) >= 2) {
		if (index != Q5_U8(ACTIVE)) {
			q5_ascii_command((const char *)Q5_U32(ACTIVE + 0x8c));
			changed = 1;
		}
		q5_wait_motion();
	}
	float x = Q5_CURRENT(0), y = Q5_CURRENT(1), z = Q5_CURRENT(2);
	float saved = FEED;
	install_tool(tool);
	if (HOMED) {
		q5_move_to_real(x, y, z, Q5_UNCHANGED, 100.0f, 1);
		FEED = saved;
	}
	q5_update_current_position(0);
	if ((int8_t)Q5_U8(Q5_CONFIG + 0x74) >= 2 && changed) {
		q5_wait_motion();
		q5_ascii_command((const char *)Q5_U32(ACTIVE + 0x88));
	}
}
