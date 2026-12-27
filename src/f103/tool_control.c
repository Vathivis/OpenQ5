#include "tool_control.h"
#include "thermal_targets_io.h"
#include "limits.h"
#include "numbers.h"
#include "report.h"
#include "single.h"
#include "single_runtime.h"
#include "state.h"
#include "travel.h"

#define FAN_SPEED Q5_U8(Q5_MOTION + 0x112)
#define PENDING Q5_U32(0x20000ce0)
#define FEED_BITS Q5_U32(Q5_MOTION + 0x1ac)
#define FLOW_SCALE Q5_F32(Q5_MOTION + 0x128)
#define Z_SPEED Q5_F32(Q5_MOTION + 0xb4)
#define Z_OFFSET Q5_F32(Q5_MOTION + 0xf8)
#define RETRACTION_FLAGS(tool) Q5_U8((tool) + 0x98)
#define SETTING(offset) Q5_F32(Q5_MIRROR + (offset))

// 0x10f9c. Stock compares the request before saturation.
void q5_set_fan(int speed, int force) {
	if (speed == FAN_SPEED)
		return;
	if (speed < 0)
		speed = 0;
	if (speed > 255)
		speed = 255;
	FAN_SPEED = speed;
	if (!PENDING || force) {
		if (!Q5_U8(Q5_MOTION + 0x111))
			for (unsigned i = 0; i < 8; ++i)
				Q5_U8(0x20000008 + i*0x198) = speed;
		q5_set_fan_duty(speed);
	}
	q5_label_int_line("Fanspeed:", speed);
}

// 0x18c4e and 0x18c50. The setter returns immediately on this board.
void q5_set_case_light(int enable) {
	(void)enable;
}

void q5_report_case_light(void) {
	q5_info_line("No case lights");
}

static void filament(uintptr_t tool, float length, int retract, uint32_t previous_feed) {
	float steps = q5_float_multiply(Q5_F32(tool + 0x10), length);
	steps = q5_float_divide(steps, FLOW_SCALE);
	// The first negation precedes conversion on recovery. The second
	// negation is an ARM integer operation, including for INT32_MIN.
	int32_t count = q5_float_to_int(retract ? steps : -steps);
	int32_t saved = Q5_PLANNED(3);
	float speed = count > 0 ? SETTING(1000) : SETTING(1016);
	if (speed < 1)
		speed = 1;
	q5_probe_move(0, 0, 0, (int32_t)(0u - (uint32_t)count), speed, 0, 0, 1);
	Q5_PLANNED(3) = saved;
	FEED_BITS = previous_feed;
}

// 0x30e88. Lift after retracting. Lower before restoring the filament.
void q5_firmware_retract(uintptr_t tool, int retract, int switching) {
	uint32_t feed = FEED_BITS;
	float length = switching ? SETTING(996) : SETTING(992);
	float lift = SETTING(1004);
	int32_t z = q5_float_to_int(q5_float_multiply(Q5_STEPS_PER_MM(2), lift));
	int retracted = RETRACTION_FLAGS(tool) & 1;
	if (retract && !retracted) {
		filament(tool, length, 1, feed);
		RETRACTION_FLAGS(tool) |= 1;
		if (z > 0) {
			q5_relative_move(0, 0, z, 0, Z_SPEED, 0, 1);
			Z_OFFSET = q5_float_subtract(Z_OFFSET, lift);
		}
	} else if (!retract && retracted) {
		length = q5_float_add(length, switching ? SETTING(1012) : SETTING(1008));
		if (z > 0) {
			q5_relative_move(0, 0, -z, 0, Z_SPEED, 0, 1);
			Z_OFFSET = q5_float_add(lift, Z_OFFSET);
		}
		filament(tool, length, 0, FEED_BITS);
		RETRACTION_FLAGS(tool) &= ~1;
	}
	FEED_BITS = feed;
}
