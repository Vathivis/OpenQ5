#include "probe_travel.h"
#include "kinematics.h"
#include "numbers.h"
#include "numeric_arithmetic.h"
#include "report.h"
#include "single.h"
#include "state.h"
#include "thermal_periodic.h"
#include "thermal_targets_io.h"

#define LEFT Q5_I32(Q5_MOTION + 0x168)
#define TOWER_Z Q5_U32(Q5_MOTION + 0xd0)
#define CONTACT_Z Q5_U32(Q5_MOTION + 0x104)
#define HOME_FLAGS Q5_U8(Q5_MOTION + 0x10e)
#define PROBE_FEED Q5_F32(Q5_MIRROR + 0x32c)

// 0x16f7c. The initial approach uses 1.5 times the sum of the Z limit
// and the configured distance in steps. Only the final scale is double.
void q5_seek_towers(float feed) {
	for (unsigned i = 0; i < 3; ++i)
		Q5_PLANNED(i) = 0;
	Q5_I32(Q5_MOTION + 0x16c) = -1;
	Q5_I32(Q5_MOTION + 0x170) = -1;
	LEFT = -1;
	HOME_FLAGS |= 0x40;
	q5_delta_towers((const int32_t *)(Q5_MOTION + 0x8c), (int32_t *)(Q5_MOTION + 0xc8));
	// EEPROM offset 0x371 is not word aligned.
	float distance;
	__builtin_memcpy(&distance, (const void *)(Q5_MIRROR + 0x371), sizeof(distance));
	float limit = q5_int_to_float((int32_t)Q5_MAX_STEPS(2));
	float steps = q5_float_add(q5_float_multiply(Q5_STEPS_PER_MM(2), distance), limit);
	int32_t travel = q5_double_to_int(q5_double_multiply(q5_float_to_double(steps), 1.5));
	q5_probe_move(0, 0, travel, 0, feed, 1, 1, 1);
	for (int i = 2; i >= 0; --i)
		Q5_OFFSET(i) = 0;
	HOME_FLAGS &= 0xbf;
}

// 0x33e58. A negative remainder indicates that the switch did not close.
// That path leaves the probe bit set and skips the return move.
float q5_probe_max(void) {
	uint32_t initial = 0;
	if (Q5_U8(Q5_DERIVED + 0x7e) == 1) {
		initial = TOWER_Z;
		CONTACT_Z = initial;
	}
	q5_wait_motion();
	uint32_t travel = 2u * (Q5_MAX_STEPS(2) - Q5_MIN_STEPS(2));
	LEFT = -1;
	Q5_MOTION_FLAGS |= 0x40;
	q5_probe_move(0, 0, (int32_t)travel, 0, PROBE_FEED, 1, 1, 1);
	int32_t remaining = LEFT;
	if (remaining < 0) {
		q5_error_line("z-max homing failed");
		return -888;
	}
	Q5_MOTION_FLAGS &= 0xbf;
	Q5_PLANNED(2) = (int32_t)((uint32_t)Q5_PLANNED(2) - remaining);
	if (Q5_U8(Q5_DERIVED + 0x7e) == 1)
		travel += initial - CONTACT_Z;
	else
		travel -= remaining;
	float result = q5_float_multiply(q5_int_to_float((int32_t)travel), Q5_MM_PER_STEP(2));
	q5_report_prefix("Z-probe max:", result, 2);
	q5_report_prefix(" X:", Q5_CURRENT(0), 2);
	q5_report_suffix(" Y:", Q5_CURRENT(1), 2);
	q5_probe_move(0, 0, (int32_t)(0u - travel), 0, PROBE_FEED, 1, 1, 1);
	return result;
}
