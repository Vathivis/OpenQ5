#include "thermal_targets.h"
#ifdef OPENQ5_STOP_GUARD
#include "simulated_stop.h"
#endif
#include "thermal_targets_io.h"
#include "thermal_channels.h"
#include "thermal_report.h"
#include "thermal_usage.h"
#include "interrupts.h"
#include "numbers.h"
#include "report.h"
#include "state.h"

#define TOOLS ((int8_t)Q5_U8(Q5_CONFIG + 0x74))
#define ACTIVE Q5_U32(Q5_HEATERS + 0x24)
#define CANCEL Q5_U8(0x2000cd6d)
#define CURRENT(h) Q5_F32((h) + 8)
#define TARGET(h) Q5_F32((h) + 12)
#define FLAGS(h) Q5_U8((h) + 0x48)

// 0x2f610. A cold target or dry run bypasses the entire wait.
// The next float above one is the first error that still requires service.
void q5_wait_heater(uintptr_t heater) {
	if (TARGET(heater) < 30 || (Q5_DEBUG & 8))
		return;
	uint32_t report = q5_millis();
	do {
		if (q5_millis() - report > 1000) {
			q5_report_temperature(0);
			report = q5_millis();
		}
		q5_periodic_service();
#ifdef OPENQ5_STOP_GUARD
		if (openq5_stopped())
			return;
#endif
	} while (__builtin_fabsf(TARGET(heater) - CURRENT(heater)) >= 0x1.000002p0f);
}

// 0x2f6c8. Restore all suspended targets before the first wait.
void q5_wait_hotends(void) {
	for (int i = 0; i < TOOLS; ++i) {
		uintptr_t heater = Q5_EXTRUDERS + i*Q5_EXTRUDER_BYTES + 0x30;
		float target = TARGET(heater);
		if (target < 0)
			TARGET(heater) = -target;
	}
	for (int i = 0; i < TOOLS; ++i)
		q5_wait_heater(Q5_EXTRUDERS + i*Q5_EXTRUDER_BYTES + 0x30);
}

static float clamp_target(float target, float maximum) {
	if (maximum < target)
		target = maximum;
	return target < 0 ? 0 : target;
}

// The comparison runtime can treat an unordered operand as greater.
// The stock reverse comparisons reject NaN at all activation thresholds.
static int above(float target, float threshold) {
	return q5_float_class(target) != Q5_NAN && target > threshold;
}

static int heating(void) {
	int active = 0;
	for (int i = 0; i < TOOLS; ++i)
		if (above(TARGET(Q5_U32(Q5_HEATERS + 4*i)), 15))
			active = 1;
	return active;
}

static void filament_move(uintptr_t tool, int length) {
	float feed = q5_float_multiply(Q5_F32(tool + 0x18), 0.25f);
	int32_t steps = q5_float_to_int(q5_float_multiply((float)length, Q5_STEPS_PER_MM(3)));
	q5_probe_move(0, 0, 0, steps, feed, 0, 0, 1);
}

// M109 uses a separate wait. Start the hold timer on the first crossing
// of the one-degree band. A later excursion does not restart this timer.
static int wait_target(uintptr_t tool) {
	uintptr_t heater = tool + 0x30;
	int warming = CURRENT(heater) < TARGET(heater);
	uint32_t report = q5_millis(), end = 0;
	int retracted = 0;
	for (;;) {
		uint32_t now = q5_millis();
		Q5_U32(0x20000cc4) = now;
		if (now - report > 1000) {
			q5_report_temperature(0);
			report = now;
		}
		q5_periodic_service();
#ifdef OPENQ5_STOP_GUARD
		if (openq5_stopped())
			return 0;
#endif
		if (CANCEL) {
			CANCEL = 0;
			return 0;
		}
		if (tool == ACTIVE && warming && !retracted) {
			int length = (int16_t)Q5_U16(tool + 0x2c);
			if (length > 0 && (int16_t)Q5_U16(tool + 0x2a) < CURRENT(heater)) {
				filament_move(tool, -length);
				retracted = 1;
			}
		}
		if (!end) {
			float target = TARGET(heater);
			float current = CURRENT(heater);
			if (warming ? !(current >= target - 1) : !(current <= target + 1))
				continue;
			end = now + 1000u*(int16_t)Q5_U16(tool + 0x28);
		}
		if (end && end - now >= 2000000000u)
			break;
	}
	if (retracted && tool == ACTIVE)
		filament_move(tool, (int16_t)Q5_U16(tool + 0x2c));
	return 1;
}

// 0x2fbf4. The caller supplies a valid index in the heater table.
void q5_set_hotend_target(float target, uint8_t tool, int watch, int wait) {
#ifdef OPENQ5_STOP_GUARD
	if (openq5_stopped())
		return;
#endif
	if (TOOLS < 1)
		return;
	int was_heating = heating();
	target = clamp_target(target, Q5_F32(Q5_CONFIG + 0x64));
	uintptr_t heater = Q5_U32(Q5_HEATERS + 4*tool);
	if (!Q5_U8(heater + 1))
		target = 0;
	TARGET(heater) = target;
	FLAGS(heater) &= 0xf9;
	q5_heater_integral_limits(heater);
	if (watch && above(target, 40))
		FLAGS(heater) |= 1;
	uintptr_t record = Q5_EXTRUDERS + tool*Q5_EXTRUDER_BYTES;
	if (q5_float_class(target) != Q5_NAN && target >= 50)
		Q5_U8(record + 0x91) = Q5_U8(record + 0x90);
	q5_report_prefix("TargetExtr", tool, 0);
	q5_report_suffix(":", target, 0);
	if (wait && above(target, 40) && __builtin_fabsf(CURRENT(heater) - TARGET(heater)) >= 2 &&
			!wait_target(record))
		return;

	int now_heating = heating();
	if (was_heating && !now_heating)
		q5_store_print_usage();
	if (!was_heating && now_heating) {
		Q5_U32(0x200020e4) = q5_millis();
		Q5_F32(0x200020e8) = 0;
		Q5_U8(Q5_MOTION + 0x10e) &= 0xfb;
	}
}

// 0x2ff18. The auxiliary output has a different channel than the bed.
void q5_set_bed_target(float target, int watch) {
#ifdef OPENQ5_STOP_GUARD
	if (openq5_stopped())
		return;
#endif
	if (Q5_U8(Q5_CONFIG + 0x75) != 1)
		return;
	target = clamp_target(target, Q5_F32(Q5_CONFIG + 0x68));
	if (target == TARGET(Q5_BED))
		return;
	uint8_t flags = FLAGS(Q5_BED);
	TARGET(Q5_BED) = target;
	flags &= 0xf9;
	if (watch && above(target, 30))
		flags |= 1;
	FLAGS(Q5_BED) = flags;
	q5_report_suffix("TargetBed:", target, 0);
	if (above(target, 15))
		Q5_U8(Q5_DUTY + Q5_U8(Q5_DERIVED + 0x30)) = 255;
	else if (Q5_MOTION_FLAGS & 1)
		Q5_U8(Q5_DUTY + Q5_U8(Q5_DERIVED + 0x30)) = 0;
}
