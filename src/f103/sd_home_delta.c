#include "sd_homing.h"
#include "numeric_arithmetic.h"
#include "report.h"

static void move_z(int32_t steps, float feed, int check) {
	q5_probe_move(0, 0, steps, 0, feed, 1, check, 1);
}

// The two approaches use the same distance. The second runs at one
// third of the feed. Keep the two different orders of the shared stores.
static void approach(int slow) {
	float feed;
	if (slow) {
		Q5_LATCHED = 0;
		feed = q5_float_divide(Q5_HOME_FEED(2), 3);
		Q5_I32(Q5_MOTION + 0x16c) = -1;
	} else {
		feed = Q5_HOME_FEED(2);
		Q5_LATCHED = 0;
	}
	for (int i = 0; i < 3; ++i)
		Q5_PLANNED(i) = 0;
	if (!slow) {
		Q5_I32(Q5_MOTION + 0x16c) = -1;
		Q5_HOME_FLAGS |= 0x40;
	}
	Q5_I32(Q5_MOTION + 0x170) = -1;
	Q5_I32(Q5_MOTION + 0x168) = -1;
	if (slow)
		Q5_HOME_FLAGS |= 0x40;
	home_towers();
	float distance;
	__builtin_memcpy(&distance, (const void *)(Q5_MIRROR + 0x371), sizeof(distance));
	float limit = q5_int_to_float((int32_t)Q5_MAX_STEPS(2));
	float steps = q5_float_add(limit, q5_float_multiply(distance, Q5_STEPS_PER_MM(2)));
	move_z(q5_double_to_int(q5_double_multiply(q5_float_to_double(steps), 1.5)), feed, 1);
	for (int i = 2; i >= 0; --i)
		Q5_OFFSET(i) = 0;
	Q5_HOME_FLAGS &= 0xbf;
	Q5_LATCHED = 0xaa;
	Q5_STABLE = 0xaa;
}

static int contacted(void) {
	for (unsigned i = 0; i < 3; ++i)
		if (Q5_ENDSTOP_ENABLED(i + 3) != 1 || !(Q5_STABLE & (2u << (2*i))))
			return 0;
	return 1;
}

static int released(void) {
	for (unsigned i = 0; i < 3; ++i)
		if (Q5_ENDSTOP_ENABLED(i + 3) == 1 && (Q5_STABLE & (2u << (2*i))))
			return 0;
	return 1;
}

static int seek(void) {
	approach(0);
	if (!contacted())
		return 0;
	float feed = q5_float_divide(Q5_HOME_FEED(2), 3);
	float back = q5_float_multiply(Q5_F32(Q5_DERIVED + 0x88), Q5_STEPS_PER_MM(2));
	move_z(q5_float_to_int(-back), feed, 1);
	if (!released())
		return 0;
	approach(1);
	if (!contacted())
		return 0;
	if (home_positive(Q5_HOME_CLEARANCE(2))) {
		float steps = q5_float_multiply(Q5_HOME_CLEARANCE(2), Q5_STEPS_PER_MM(2));
		float directed = q5_float_multiply(steps, q5_int_to_float(Q5_HOME_DIR(2)));
		move_z(q5_float_to_int(-directed), Q5_HOME_FEED(2), 1);
		return released();
	}
	return 1;
}

static void align_towers(void) {
	struct __attribute__((packed)) Trim { int16_t value; };
	int32_t adjustment[3];
	for (unsigned i = 0; i < 3; ++i) {
		uintptr_t address = Q5_MIRROR + 0x37d + 2*i;
		int16_t trim = ((volatile struct Trim *)address)->value;
		adjustment[i] = (int32_t)(0u - Q5_MIN_STEPS(i) - trim);
	}
	int32_t lowest = adjustment[0];
	for (unsigned i = 1; i < 3; ++i)
		if (adjustment[i] < lowest)
			lowest = adjustment[i];
	Q5_PLANNED(0) = 0;
	Q5_PLANNED(1) = 0;
	Q5_PLANNED(2) = (int32_t)Q5_MAX_STEPS(2);
	home_towers();
	for (unsigned i = 0; i < 3; ++i)
		Q5_HOME_TOWER(i) = Q5_HOME_TOWER(i) - adjustment[i] + lowest;
	move_z(lowest, Q5_HOME_FEED(2), 0);
}

// 0x1704c. A failed switch check reports a pause and clears the homed
// bit. The adjustment and final tool selection still run on that path.
void q5_home_delta(void) {
	if (!seek()) {
		Q5_HOME_STATE &= 0xfe;
		q5_output("RequestPause:Homing failed!");
	}
	align_towers();
	Q5_PLANNED(0) = 0;
	Q5_PLANNED(1) = 0;
	float maximum = q5_int_to_float((int32_t)Q5_MAX_STEPS(2));
	float lift = q5_float_multiply(Q5_F32(Q5_MOTION + 0x12c), Q5_STEPS_PER_MM(2));
	Q5_PLANNED(2) = q5_float_to_int(q5_float_subtract(maximum, lift));
	for (unsigned i = 0; i < 3; ++i)
		Q5_U32(Q5_MOTION + 0xf0 + 4*i) = 0;
	home_towers();
	for (unsigned i = 0; i < 3; ++i)
		Q5_HOME_LIMIT(i) = Q5_HOME_TOWER(i);
	if (home_positive(Q5_HOME_CLEARANCE(2))) {
		float old = q5_int_to_float(Q5_I32(Q5_MOTION + 0x134));
		float steps = q5_float_multiply(Q5_STEPS_PER_MM(2), Q5_HOME_CLEARANCE(2));
		Q5_I32(Q5_MOTION + 0x134) = q5_float_to_int(q5_float_add(old, steps));
	}
	q5_select_extruder(Q5_U8(Q5_U32(Q5_HEATERS + 0x24)));
}
