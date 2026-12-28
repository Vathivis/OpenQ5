#include "display_dispatch_io.h"
#include "numbers.h"
#include "services.h"
#include "state.h"
#include "thermal_targets_io.h"
#include "travel.h"

#define LEVEL_LIFT Q5_U8(0x200027ea)
#define LEVEL_FEED Q5_F32(Q5_MIRROR + 0x32c)

static void level_step(float step, int down) {
	if (LEVEL_LIFT == 1) {
		LEVEL_LIFT = 0;
		// The panel inlines move_to_real with the current X and Y.
		q5_move_to_real(Q5_UNCHANGED, Q5_UNCHANGED, 0, Q5_UNCHANGED, LEVEL_FEED, 1);
		q5_wait_motion();
	}
	float feed = LEVEL_FEED;
	float steps = q5_float_multiply(Q5_STEPS_PER_MM(2), step);
	q5_probe_move(0, 0, q5_float_to_int(down ? -steps : steps), 0, feed, 1, 1, 1);
}

// 0x19350
void q5_level_raise(float step) {
	level_step(step, 0);
}

// 0x194a0
void q5_level_lower(float step) {
	level_step(step, 1);
}
