#include "sd_homing.h"
#include "position.h"
#include "report.h"

// 0x17484. The Delta path always seeks all three towers. The axis
// arguments share the caller's interface with Cartesian homing.
void q5_home_axes(int x, int y, int z) {
	(void)x;
	(void)y;
	(void)z;
	unsigned leveling = (Q5_MOTION_FLAGS >> 5) & 1;
	q5_set_autolevel(0);
	Q5_HOME_STATE |= 1;
	if (Q5_ENDSTOP_ENABLED(3) != 1 || Q5_ENDSTOP_ENABLED(4) != 1 || Q5_ENDSTOP_ENABLED(5) != 1)
		q5_error_line("Hardware setup inconsistent. Delta cannot home without max endstops.");
	q5_home_delta();

	// The application inlines the movement and position update here.
	float height = q5_float_subtract(Q5_F32(Q5_MOTION + 0x1a4), Q5_F32(Q5_MOTION + 0x12c));
	q5_move_to_real(0, 0, height, Q5_UNCHANGED, Q5_HOME_FEED(2), 1);
	q5_update_current_position(0);
	Q5_LAST_MM(2) = Q5_CURRENT(2);
	Q5_LAST_MM(0) = Q5_CURRENT(0);
	Q5_LAST_MM(1) = Q5_CURRENT(1);
	q5_report_position("homeAxis ");
	q5_set_autolevel(leveling);
}
