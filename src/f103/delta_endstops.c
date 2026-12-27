#include "delta_endstops.h"
#include "limits.h"
#include "step_limits.h"

static void stop_towers(uintptr_t move) {
	for (unsigned axis = 0; axis < 3; ++axis)
		stop_axis(move, axis);
	STEP_Z_HIT = Q5_U32(move + 0x194);
}

static int probing(uintptr_t segment, uintptr_t move) {
	if (Q5_PROBE_ENABLED == 1 && step_toward(Q5_U8(segment), 2, 0) &&
			Q5_PROBE_ENABLED == 1 && (Q5_STABLE & 0x80)) {
		if (STEP_GEOMETRY == 3)
			stop_towers(move);
		else {
			stop_axis(move, 2);
			STEP_Z_HIT = Q5_U32(move + 0x194);
		}
		Q5_U32(move + 0x194) = 0;
		return 1;
	}
	if (STEP_GEOMETRY == 3) {
		if ((Q5_U8(segment) & 0x77) == 0x77 && (Q5_STABLE & 0x2a)) {
			stop_towers(move);
			return 1;
		}
	} else if (step_toward(Q5_U8(segment), 2, 1) && step_contact(2, 1)) {
		stop_axis(move, 2);
		STEP_Z_HIT = Q5_U32(move + 0x194);
		return 1;
	}
	return 0;
}

// 0x38e18. Check the segment against the debounced inputs. A probe
// contact and a normal limit stop have different remaining-step rules.
int q5_delta_endstops(uintptr_t segment, uintptr_t move, int check) {
	if (Q5_MOTION_FLAGS & 0x40) {
		q5_sample_endstops();
		if (probing(segment, move))
			return 1;
		if (!check)
			return 0;
	} else {
		if (!check)
			return 0;
		q5_sample_endstops();
		if (!(Q5_STABLE & 0x7f))
			return 0;
	}

	// Test X+, Y+, X-, Y-, Z+, Z- in order. A paired motor stop
	// can clear the next direction before the next test.
	static const uint8_t axes[] = {0, 1, 0, 1, 2, 2};
	int coupled = step_coupled();
	unsigned hits = 0;
	for (unsigned i = 0; i < sizeof(axes); ++i) {
		unsigned axis = axes[i];
		int positive = i < 2 || i == 4;
		if (i == 2 && !coupled && STEP_GEOMETRY == 3) {
			++i;
			continue;
		}
		uintptr_t direction = coupled ? move + 0x10 : segment;
		if (!step_toward(Q5_U8(direction), axis, positive) || !step_contact(axis, positive))
			continue;
		if (!coupled && positive) {
			if (axis == 2) {
				if (Q5_ENDSTOP_ENABLED(5) == 1 && STEP_Z_HIT)
					STEP_Z_HIT = Q5_U32(move + 0x194);
			} else if (STEP_GEOMETRY == 3) {
				uintptr_t hit = Q5_MOTION + 0x16c + 4*axis;
				if (Q5_I32(hit) < 0)
					Q5_U32(hit) = Q5_U32(move + 0x194);
			}
		}
		Q5_U32(segment) &= ~(0x10u << axis);
		stop_axis(move, axis);
		++hits;
	}
	if (!coupled && STEP_GEOMETRY == 3 && (Q5_U8(Q5_MOTION + 0x10e) & 0x40))
		return hits == 3;
	return hits != 0;
}
