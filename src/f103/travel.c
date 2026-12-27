#include "travel.h"
#include "interrupts.h"
#include "numbers.h"
#include "position.h"
#include "report.h"
#include "services.h"
#include "single.h"
#include "state.h"

#define FLAGS Q5_U8(Q5_MOTION + 0x10d)
#define MINIMUM_TEMP Q5_F32(Q5_CONFIG + 0x60)
#define CURRENT_TEMP Q5_F32(Q5_U32(Q5_HEATERS + 0x24) + 0x38)
#define FEED Q5_F32(Q5_MOTION + 0x1ac)

static float units(float value) {
	double factor = Q5_U8(0x20002020) ? 0.03937 : 1.0;
	return q5_double_to_float(q5_float_to_double(value) * factor);
}

// 0x10b8e. The inch factor is stored as a double. Each sum rounds to float first.
void q5_report_position(const char *error) {
	float x = Q5_CURRENT(0), y = Q5_CURRENT(1), z = Q5_CURRENT(2);
	if (q5_float_class(x) >= Q5_INFINITY || q5_float_class(y) >= Q5_INFINITY ||
			q5_float_class(z) >= Q5_INFINITY)
		q5_error_line(error);
	x += Q5_F32(Q5_MOTION + 0xf0);
	y += Q5_F32(Q5_MOTION + 0xf4);
	z += Q5_F32(Q5_MOTION + 0xf8);
	q5_report_prefix("X:", units(x), 2);
	q5_report_prefix(" Y:", units(y), 2);
	q5_report_prefix(" Z:", units(z), 3);
	q5_report_suffix(" E:", units((float)Q5_PLANNED(3) * Q5_MM_PER_STEP(3)), 4);
}

// 0x150a4. A rejected request restores the commanded position to the actual steps.
int q5_position_allowed(float x, float y, float z) {
	if ((FLAGS & 32) || Q5_U8(Q5_CONFIG + 4) != 3)
		return 1;
	float bottom = Q5_U8(0x2000288e) == 34 ? -300.0f : 0.0f;
	double top = Q5_F32(Q5_DERIVED + 0x94) + ((double)Q5_F32(Q5_MOTION + 0x1a4) + 0.05);
	if (z >= bottom && z <= top && y*y + x*x <= Q5_F32(Q5_MOTION + 0x144))
		return 1;
	q5_update_current_position(1);
	q5_report_position("isPositionAllowed ");
	return 0;
}

static int allow_extrusion(void) {
	// The threshold is the first binary32 number above 30.
	return !(Q5_DEBUG & 8) && (MINIMUM_TEMP < 0x1.e00002p+4f ||
		MINIMUM_TEMP < CURRENT_TEMP || (FLAGS & 128));
}

// 0x15c0c. A missing E coordinate leaves the previous E destination untouched.
int q5_move_to_real(float x, float y, float z, float e, float feed, int optimize) {
	float xyz[3] = {x, y, z};
	for (unsigned i = 0; i < 3; ++i) {
		if (xyz[i] == Q5_UNCHANGED)
			xyz[i] = Q5_CURRENT(i);
		else
			Q5_CURRENT(i) = xyz[i];
	}
	q5_apply_rotation(q5_float_add(Q5_OFFSET(0), xyz[0]), q5_float_add(Q5_OFFSET(1), xyz[1]),
		q5_float_add(q5_float_add(Q5_OFFSET(2), xyz[2]), Q5_F32(0x20001cd4)), xyz, xyz+1, xyz+2);
	for (unsigned i = 0; i < 3; ++i) {
		float steps = q5_float_multiply(Q5_STEPS_PER_MM(i), xyz[i]);
		Q5_DESTINATION(i) = q5_float_to_int(q5_floor_float(q5_float_add(steps, 0.5f)));
	}
	if (e != Q5_UNCHANGED && allow_extrusion())
		Q5_DESTINATION(3) = q5_float_to_int(q5_float_multiply(Q5_STEPS_PER_MM(3), e));
	if (feed != Q5_UNCHANGED)
		FEED = feed;
	if (Q5_U8(Q5_DERIVED + 0x7e) != 1) {
		q5_survey_move(0, optimize);
		return 1;
	}
	if (q5_delta_queue(0, optimize, 1))
		return 1;
	q5_warning_line("moveToReal / queueDeltaMove returns error");
	return 0;
}

// 0x15a60. This move uses machine coordinates. Each requested coordinate
// truncates to an integer step without applying the rotation matrix.
int q5_move_to(float x, float y, float z, float e, float feed) {
	float xyz[] = {x, y, z};
	for (unsigned i = 0; i < 3; ++i) {
		if (xyz[i] == Q5_UNCHANGED)
			continue;
		float mm = q5_float_add(Q5_OFFSET(i), xyz[i]);
		if (i == 2)
			mm = q5_float_add(mm, Q5_F32(0x20001cd4));
		Q5_DESTINATION(i) = q5_float_to_int(q5_float_multiply(mm, Q5_STEPS_PER_MM(i)));
	}
	if (e != Q5_UNCHANGED)
		Q5_DESTINATION(3) = q5_float_to_int(q5_float_multiply(Q5_STEPS_PER_MM(3), e));
	if (feed != Q5_UNCHANGED)
		FEED = feed;
	if (Q5_U8(Q5_DERIVED + 0x7e) == 1) {
		if (!q5_delta_queue(0, 1, 0)) {
			q5_warning_line("moveTo / queueDeltaMove returns error");
			return 0;
		}
	} else {
		q5_survey_move(0, 1);
	}
	q5_update_current_position(0);
	return 1;
}

// 0x16cf8. M402 without X, Y or Z restores all three axes. E is independent.
void q5_restore_coordinates(int x, int y, int z, int e, float feed) {
	if (Q5_F32(Q5_MOTION + 0x1e4) < 0)
		return;
	int all = (x | y | z) != 1;
	int selected[] = {x, y, z};
	float xyz[] = {Q5_UNCHANGED, Q5_UNCHANGED, Q5_UNCHANGED};
	for (unsigned i = 0; i < 3; ++i) {
		if (all || selected[i]) {
			xyz[i] = Q5_F32(Q5_MOTION + 0x1d4 + 4*i);
			Q5_LAST_MM(i) = xyz[i];
		}
	}
	float extrusion = e ? Q5_F32(Q5_MOTION + 0x1e0) : Q5_UNCHANGED;
	q5_move_to_real(xyz[0], xyz[1], xyz[2], extrusion, feed, 1);
	FEED = Q5_F32(Q5_MOTION + 0x1e4);
	q5_update_current_position(0);
}

// 0x1c8a8. Relative displacements arrive as signed step counts.
void q5_relative_move(int32_t x, int32_t y, int32_t z, int32_t e, float feed, int wait, int optimize) {
	Q5_LAST_MM(0) += (float)x * Q5_MM_PER_STEP(0);
	Q5_LAST_MM(1) += (float)y * Q5_MM_PER_STEP(1);
	Q5_LAST_MM(2) += (float)z * Q5_MM_PER_STEP(2);
	if (!q5_position_allowed(Q5_LAST_MM(0), Q5_LAST_MM(1), Q5_LAST_MM(2)))
		return;
	if ((int8_t)Q5_U8(Q5_CONFIG + 0x74) > 0) {
		if ((Q5_DEBUG & 8) || (MINIMUM_TEMP >= 0x1.e00002p+4f &&
				CURRENT_TEMP < MINIMUM_TEMP && !(FLAGS & 128)))
			e = 0;
	}
	int32_t destination = (int32_t)((uint32_t)Q5_PLANNED(3) + (uint32_t)e);
	q5_move_to_real(Q5_LAST_MM(0), Q5_LAST_MM(1), Q5_LAST_MM(2),
		(float)destination * Q5_MM_PER_STEP(3), feed, optimize);
	q5_update_current_position(0);
	if (wait)
		q5_wait_motion();
	Q5_U32(0x20000cc4) = q5_millis();
}
