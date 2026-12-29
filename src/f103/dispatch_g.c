#include "command_io.h"
#ifdef OPENQ5_STOP_GUARD
#include "simulated_stop.h"
#endif
#include "arc_move.h"
#include "command_support.h"
#include "config.h"
#include "correction.h"
#include "display_dispatch_io.h"
#include "display_menu.h"
#include "g32.h"
#include "interrupts.h"
#include "kinematics.h"
#include "limits.h"
#include "linear_move.h"
#include "numbers.h"
#include "numeric_arithmetic.h"
#include "numeric_convert.h"
#include "position.h"
#include "probe.h"
#include "probe_travel.h"
#include "report.h"
#include "report_io.h"
#include "runtime.h"
#include "sd_receiver_io.h"
#include "settings.h"
#include "single.h"
#include "single_runtime.h"
#include "state.h"
#include "stop.h"
#include "survey.h"
#include "thermal_periodic.h"
#include "thermal_targets.h"
#include "thermal_targets_io.h"
#include "tool_control.h"
#include "travel.h"

#define INCHES Q5_U8(Q5_MOTION + 0x108)
#define RELATIVE Q5_U8(Q5_MOTION + 0x10a)
#define FEED Q5_F32(Q5_MOTION + 0x1ac)
#define GEOMETRY Q5_U8(Q5_CONFIG + 4)
#define GRID ((Q5Correction *)Q5_MOTION)
#define HOME_PENDING Q5_U8(0x20002302)
#define LEVEL_STAGE Q5_U8(0x2000cb5e)
#define RESTORE_MOVE Q5_U8(Q5_UI + 0x1d8)
#define HEIGHT Q5_F32(Q5_MOTION + 0x1a4)

enum { X = 8, Y = 16, Z = 32, XYZ = 56, E = 64, S = 0x400, P = 0x800 };

// A resume sequence can discard a move below the saved height without
// updating the last command time. Recording the file position comes first.
static int linear(Q5Command *command) {
	q5_record_position(Q5_PRINT_STATE);
	float height = Q5_F32(Q5_UI + 0x1dc);
	if (command->z < height && !q5_float_equal(height, 0))
		return 0;
	RESTORE_MOVE = 0;
	if (command->fields & S) {
		if (command->s)
			Q5_U8(Q5_MOTION + 0x10d) |= 32;
		else
			Q5_U8(Q5_MOTION + 0x10d) &= 0xdf;
	}
	if (q5_linear_move(command)) {
		if (Q5_U8(Q5_DERIVED + 0x7e) == 1) {
			if (!q5_delta_queue(0, 1, 1))
				q5_warning_line("executeGCode / queueDeltaMove returns error");
		} else {
			q5_survey_move(0, 1);
		}
	}
	return 1;
}

static void dwell(const Q5Command *command) {
	q5_wait_motion();
	uint32_t duration = command->fields & P ? (uint32_t)command->p : 0;
	if (command->fields & S)
		duration = 1000u * command->s;
	uint32_t end = q5_millis() + duration;
	while (end - q5_millis() < 2000000000u) {
#ifdef OPENQ5_STOP_GUARD
		if (openq5_stopped())
			return;
#endif
		q5_receive_commands();
		q5_periodic_service();
	}
}

static void home(const Q5Command *command) {
	if (RESTORE_MOVE == 1)
		return;
	unsigned fields = command->fields;
	int all = !(fields & (XYZ | E));
	if (fields & E)
		Q5_PLANNED(3) = 0;
	if (all || (fields & XYZ)) {
		int x = all || (fields & X);
		int y = all || (fields & Y);
		int z = all || (fields & Z);
		if (GEOMETRY == 3)
			q5_home_axes(x, y, z);
		else
			q5_home_cartesian(x, y, z);
	}
	if (HOME_PENDING == 1 && LEVEL_STAGE == 2) {
		LEVEL_STAGE = 0;
		HOME_PENDING = 0;
		Q5_U8(0x20002303) = 2;
	}
	if (Q5_U8(0x2000c72c) == 1) {
		Q5_U8(0x2000c72c) = 0;
		Q5_U8(0x20002303) = 1;
	}
	q5_update_current_position(0);
}

static int adjust_height(float average) {
	if (Q5_ENDSTOP_ENABLED(5) != 1) {
		Q5_PLANNED(2) = q5_float_to_int(q5_float_multiply(Q5_STEPS_PER_MM(2), average));
		q5_output("Adjusted z origin");
		return 1;
	}
	int valid = 1;
	if (GEOMETRY == 3) {
		q5_update_current_position(0);
		HEIGHT = q5_float_add(q5_float_subtract(average, Q5_CURRENT(2)), HEIGHT);
		q5_update_kinematics();
		q5_home_axes(1, 1, 1);
	} else {
		Q5_PLANNED(2) = q5_float_to_int(q5_float_multiply(Q5_STEPS_PER_MM(2), average));
		float maximum = q5_probe_max();
		if (q5_float_equal(maximum, -888))
			valid = 0;
		else
			HEIGHT = q5_float_subtract(q5_float_add(maximum, average), Q5_F32(Q5_DERIVED + 0x94));
	}
	q5_info_line("Reset Z height");
	q5_report_suffix("Printer height:", HEIGHT, 2);
	return valid;
}

// G29 is the three-point average. A failed sample jumps directly to
// reporting. A failed upper switch still restores the feed and leveling state.
static void average_height(const Q5Command *command) {
	q5_probe_start(1);
	unsigned restore = (Q5_MOTION_FLAGS >> 5) & 1;
	q5_set_autolevel(0);
	float feed = FEED;
	int valid = 1;
	float sum = 0;
	for (unsigned i = 0; i < 3; ++i) {
		q5_move_to(Q5_F32(Q5_MIRROR + 0x330 + 8*i), Q5_F32(Q5_MIRROR + 0x334 + 8*i),
			Q5_UNCHANGED, Q5_UNCHANGED, Q5_F32(Q5_MIRROR + 0x348));
		float z = q5_probe_measure(i == 0, i == 2, 1, i != 0);
		if (q5_float_equal(z, -888)) {
			valid = 0;
			break;
		}
		sum = i ? q5_float_add(z, sum) : z;
	}
	if (valid) {
		double scaled = q5_double_multiply(q5_float_to_double(sum), 0x1.5555555555519p-2);
		float average = q5_double_to_float(scaled);
		q5_report_suffix("Z-probe average height:", average, 2);
		if ((command->fields & S) && command->s)
			valid = adjust_height(average);
		FEED = feed;
		q5_set_autolevel(restore);
		if (valid && (command->fields & S) && command->s == 2)
			q5_settings_store(0);
	}
	q5_update_current_position(1);
	q5_report_position("G29 ");
	q5_probe_end();
	FEED = feed;
	if (!valid)
		q5_fatal_stop("G29 leveling failed!");
}

static void single_probe(const Q5Command *command) {
	uint8_t mode = command->fields & P ? (uint8_t)command->p : 3;
	float z = q5_probe_measure(mode & 1, (mode >> 1) & 1, 1, 1);
	if (!q5_float_equal(z, -888)) {
		q5_update_current_position(mode & 1);
		return;
	}
	q5_fatal_stop("G30 leveling failed!");
	q5_fatal_report();
	Q5_U8(0x2000cdaa) = 0;
	Q5_U8(0x2000cda8) = 0;
	Q5_U8(0x2000cda9) = 0;
	Q5_U8(0x2000cdab) = 0;
	q5_fill_bytes((void *)0x2000cd98, 12, 0);
	q5_fill_backward((void *)0x2000cda4, 4, 0);
	q5_fill_backward((void *)0x20001974, 201, 0);
}

static void mesh(const Q5Command *command) {
	if (command->extra & 0x200) {
		q5_mesh_list(GRID);
	} else if (command->extra & 4) {
		q5_mesh_reset();
	} else if (command->fields & XYZ) {
		if ((command->fields & XYZ) == XYZ)
			q5_mesh_edit(GRID, command->x, command->y, command->z);
		else
			q5_error_line("You need to define X, Y and Z to set a point!");
	} else {
		float feed = FEED;
		if (!q5_survey_entry()) {
			q5_fatal_stop("G33 failed!");
			q5_fatal_report();
			return;
		}
		if (HOME_PENDING == 1 && LEVEL_STAGE == 0)
			LEVEL_STAGE = 1;
		FEED = feed;
	}
}

static float millimeters(float value) {
	return INCHES ? q5_double_to_float(q5_double_multiply(q5_float_to_double(value), 25.4)) : value;
}

static void set_position(const Q5Command *command) {
	float request[] = {command->x, command->y, command->z};
	float offsets[3];
	for (unsigned i = 0; i < 3; ++i)
		offsets[i] = command->fields & (X << i)
			? q5_float_subtract(millimeters(request[i]), Q5_CURRENT(i)) : Q5_F32(Q5_MOTION + 0xf0 + 4*i);
	q5_set_g92_offsets(offsets[0], offsets[1], offsets[2]);
	if (command->fields & E)
		Q5_PLANNED(3) = q5_float_to_int(q5_float_multiply(Q5_STEPS_PER_MM(3), millimeters(command->e)));
}

static int threshold_above(float a, float b) {
	// HI tests the comparison flags, including the unordered case.
	return (q5_float_reverse_flags(a, b) & 0x60000000u) == 0x20000000u;
}

static int within_limit(float change) {
	return !(q5_float_compare_flags(__builtin_fabsf(change), 0x1.400002p3f) & 0x20000000u);
}

static float measured_radius(void) {
	uint32_t tower = Q5_U32(Q5_MOTION + 0xcc);
	if (Q5_MOTION_FLAGS & 128) {
		float steps = q5_uint_to_float(tower);
		float square = q5_float_subtract(Q5_F32(0x20002054), q5_float_multiply(steps, steps));
		return q5_float_multiply(Q5_MM_PER_STEP(2), q5_sqrt_single(square));
	}
	uint32_t square = Q5_U32(0x20002054) - tower*tower;
	uint32_t radius = q5_double_to_uint(q5_sqrt_double(q5_uint_to_double(square)));
	return q5_float_multiply(q5_uint_to_float(radius), Q5_MM_PER_STEP(2));
}

static int radius(const Q5Command *command) {
	float value;
	if (!q5_float_equal(command->r, 0)) {
		if (!within_limit(command->r))
			return 0;
		float saved;
		__builtin_memcpy(&saved, (const void *)(Q5_MIRROR + 0x375), sizeof(saved));
		value = q5_float_add(saved, command->r);
	} else {
		if (!q5_float_equal(Q5_CURRENT(0), 0) || !q5_float_equal(Q5_CURRENT(1), 0)) {
			q5_error_line("First move to touch at x,y=0,0 to auto-set radius.");
			return 1;
		}
		value = measured_radius();
	}
	if (GEOMETRY == 3) {
		Q5_F32(Q5_MOTION + 0x148) = value;
		q5_update_kinematics();
		q5_nv_float(0x375, value);
		q5_report_suffix("Rod Radius set to: ", value, 3);
		q5_refresh_checksum();
	}
	return 1;
}

static int floors(const Q5Command *command, float z) {
	static const char *const labels[] = {"X (A) tower floor set to: ",
		"Y (B) tower floor set to: ", "Z (C) tower floor set to: "};
	float change[] = {command->x, command->y, command->z};
	int valid = 1;
	for (unsigned i = 0; i < 3; ++i) {
		if (!(command->fields & (X << i)))
			continue;
		if (!within_limit(change[i])) {
			valid = 0;
			continue;
		}
		if (i != 2 && GEOMETRY != 3)
			continue;
		uintptr_t floor = Q5_MOTION + 0x198 + 8*i;
		Q5_F32(floor) = q5_float_add(q5_float_add(change[i], z), Q5_F32(floor));
		q5_update_kinematics();
		q5_report_suffix(labels[i], Q5_F32(floor), 3);
		q5_nv_float(0x85 + 4*i, Q5_F32(floor));
		q5_refresh_checksum();
	}
	return valid;
}

// G100 limits each axis independently. Valid floor adjustments can persist
// when another axis is rejected. Some error paths still request the Z lift.
static void calibrate(const Q5Command *command) {
	float z = Q5_CURRENT(2);
	if (!threshold_above(q5_float_divide(z, HEIGHT), 0.1f)) {
		q5_error_line("Calibration code is limited to bottom 10% of Z height");
		return;
	}
	int adjust_radius = command->extra & 4;
	if (adjust_radius && (command->fields & XYZ)) {
		q5_error_line("Cannot set radius and floor at same time.");
	} else if (!(adjust_radius ? radius(command) : floors(command, z))) {
		q5_error_line("Calibration movement is limited to 10mm.");
	}
	q5_move_to(Q5_UNCHANGED, Q5_UNCHANGED, 12, Q5_UNCHANGED, Q5_UNCHANGED);
}

static void clear_xy_offsets(void) {
	float feed = FEED;
	Q5_OFFSET(0) = Q5_OFFSET(1) = 0;
	q5_move_to_real(Q5_CURRENT(0), Q5_CURRENT(1), Q5_CURRENT(2), Q5_UNCHANGED,
		Q5_F32(Q5_MOTION + 0xbc), 1);
	FEED = feed;
	q5_update_current_position(0);
}

static void store_trim(unsigned offset, int32_t value) {
	uint16_t trim = (uint16_t)value;
	q5_nv_write(offset, &trim, 2);
	__builtin_memcpy((void *)(Q5_MIRROR + offset), &trim, 2);
	q5_refresh_checksum();
}

// G132 measures relative endstop trims. G133 measures travel from the
// software limits. Both finish with a retreat and full delta homing.
static void tower_offsets(const Q5Command *command) {
	int absolute = command->g == 133;
	unsigned restore = (Q5_MOTION_FLAGS >> 5) & 1;
	q5_set_autolevel(0);
	q5_set_g92_offsets(0, 0, 0);
	if (absolute) {
		for (unsigned i = 0; i < 3; ++i) {
			Q5_PLANNED(i) = 0;
			Q5_I32(Q5_MOTION + 0xc8 + 4*i) = 0;
		}
	}
	q5_seek_towers(Q5_F32(Q5_MOTION + 0xc4));
	int32_t left[] = {Q5_I32(0x20002084), Q5_I32(0x20002088), Q5_I32(0x20002080)};
	uint32_t reference;
	if (absolute) {
		reference = Q5_MAX_STEPS(2) - Q5_MIN_STEPS(2) + 1000;
	} else {
		int32_t longest = left[0] > left[1] ? left[0] : left[1];
		reference = longest > left[2] ? longest : left[2];
	}
	int32_t trim[3];
	for (unsigned i = 0; i < 3; ++i)
		trim[i] = (int32_t)(reference - left[i]);
	q5_label_int_line("Tower 1:", trim[0]);
	q5_label_int_line("Tower 2:", trim[1]);
	q5_label_int_line("Tower 3:", trim[2]);
	if (!absolute && (command->fields & S) && command->s >= 1)
		for (unsigned i = 0; i < 3; ++i)
			store_trim(0x37d + 2*i, trim[i]);
	if (absolute)
		q5_set_autolevel(restore);
	float feed = Q5_F32(Q5_MOTION + 0xc4);
	float z;
	if (absolute) {
		feed = q5_float_divide(feed, 3);
		z = -q5_float_multiply(Q5_STEPS_PER_MM(2), Q5_F32(Q5_DERIVED + 0x88));
	} else {
		z = q5_float_multiply(-5, Q5_STEPS_PER_MM(2));
	}
	q5_probe_move(0, 0, q5_float_to_int(z), 0, feed, 1, !absolute, 1);
	q5_home_axes(1, 1, 1);
}

#define TOOL(i) (Q5_EXTRUDERS + (i)*Q5_EXTRUDER_BYTES)
#define TOOL_COUNT ((int8_t)Q5_U8(Q5_CONFIG + 0x74))
#define MAX_TOOLS 6

// G134 compares each selected nozzle with the reference nozzle three times.
static int tool_samples(int reference, int selected, float offset) {
	float sums[MAX_TOOLS] = {0}, minimum[MAX_TOOLS], maximum[MAX_TOOLS];
	for (unsigned pass = 0; pass < 3; ++pass) {
		q5_select_extruder(reference);
		float base = q5_probe_measure(0, 0, 1, 1);
		if (q5_float_equal(base, -888))
			return 0;
		for (int i = 0; i < TOOL_COUNT; ++i) {
			if (i == reference || (selected >= 0 && selected != i))
				continue;
			Q5_I32(TOOL(i) + 12) = 0;
			q5_select_extruder(i);
			float z = q5_probe_measure(0, 0, 1, 1);
			if (q5_float_equal(z, -888))
				return 0;
			float difference = q5_float_add(q5_float_subtract(z, base), offset);
			if (!pass) {
				sums[i] = minimum[i] = maximum[i] = difference;
				continue;
			}
			sums[i] = q5_float_add(sums[i], difference);
			if (difference < minimum[i])
				minimum[i] = difference;
			if (maximum[i] < difference)
				maximum[i] = difference;
			if (!threshold_above(q5_float_subtract(maximum[i], minimum[i]), 0.05f)) {
				q5_error_line("Deviation between measurements were too big, please repeat.");
				return 0;
			}
		}
	}
	for (int i = 0; i < TOOL_COUNT; ++i) {
		if (selected < 0 || selected == i) {
			float steps = q5_float_multiply(sums[i], Q5_STEPS_PER_MM(2));
			Q5_I32(TOOL(i) + 12) = q5_float_to_int(q5_float_divide(steps, 3));
		}
	}
	return 1;
}

static void compare_tools(const Q5Command *command) {
	int reference = command->fields & P ? command->p : 0;
	int selected = command->fields & S ? command->s : -1;
	float offset = command->fields & Z ? command->z : 0;
	if (TOOL_COUNT < 2 || TOOL_COUNT > MAX_TOOLS || reference < 0 || reference >= MAX_TOOLS)
		return;
	uint8_t old = Q5_U8(Q5_U32(Q5_HEATERS + 0x24));
	Q5_I32(TOOL(reference) + 12) = 0;
	float targets[MAX_TOOLS];
	for (int i = 0; i < TOOL_COUNT; ++i)
		targets[i] = Q5_F32(TOOL(i) + 0x3c);
	q5_move_to_real(Q5_UNCHANGED, Q5_UNCHANGED, 20, Q5_UNCHANGED, Q5_F32(Q5_MOTION + 0xc4), 1);
	q5_wait_motion();
	for (int i = 0; i < TOOL_COUNT; ++i)
		q5_set_hotend_target(targets[i] < 0 ? 0 : targets[i], i, 0, 0);
	for (int i = 0; i < TOOL_COUNT; ++i)
		if (Q5_F32(TOOL(i) + 0x38) < 0)
			q5_set_hotend_target(targets[i] < 0 ? 0 : targets[i], i, 0, 1);
	q5_probe_start(1);
	if (tool_samples(reference, selected, offset))
		q5_settings_store(0);
	q5_select_extruder(old);
	q5_probe_end();
	for (int i = 0; i < TOOL_COUNT; ++i)
		q5_set_hotend_target(targets[i], i, 0, 0);
	for (int i = 0; i < TOOL_COUNT; ++i)
		q5_set_hotend_target(targets[i], i, 0, !threshold_above(targets[i], 0x1.400002p5f));
}

// 0x113cc. The timestamp is updated even for unknown commands.
void q5_dispatch_g(Q5Command *command) {
	switch (command->g) {
	case 0:
	case 1:
		if (!linear(command))
			return;
		break;
	case 2:
	case 3:
		q5_arc_move(command);
		break;
	case 4:
		dwell(command);
		break;
	case 10:
	case 11:
		if (TOOL_COUNT > 0) {
			int switching = TOOL_COUNT >= 2 && (command->fields & S) && command->s >= 1;
			q5_firmware_retract(Q5_U32(Q5_HEATERS + 0x24), command->g == 10, switching);
		}
		break;
	case 20:
	case 21:
		INCHES = command->g == 20;
		break;
	case 28:
		home(command);
		break;
	case 29:
		average_height(command);
		break;
	case 30:
		single_probe(command);
		break;
	case 31:
		q5_sample_endstops();
		q5_sample_endstops();
		q5_print_text("Z-probe state:");
		q5_output(Q5_PROBE_ENABLED == 1 && (Q5_STABLE & 128) ? "H " : "L ");
		break;
	case 32:
		if (!q5_g32_level(command)) {
			q5_fatal_stop("G32 leveling failed!");
			q5_fatal_report();
		}
		break;
	case 33:
		mesh(command);
		break;
	case 90:
	case 91:
		RELATIVE = command->g == 91;
		if (command->from_script)
			q5_info_line(RELATIVE ? "Relative positioning" : "Absolute positioning");
		break;
	case 92:
		set_position(command);
		break;
	case 100:
		calibrate(command);
		break;
	case 131:
		clear_xy_offsets();
		break;
	case 132:
	case 133:
		tower_offsets(command);
		break;
	case 134:
		compare_tools(command);
		break;
	case 135:
		q5_update_current_position(0);
		q5_print_text("PosFromSteps:");
		q5_report_position("G134 ");
		break;
	case 333:
		Q5_U8(0x2000cda8) = 1;
		Q5_U8(0x2000cda9) = 1;
		Q5_U8(0x2000cdab) = 1;
		break;
	default:
		if (Q5_DEBUG & 4) {
			q5_print_text("Unknown command:");
			q5_print_command(command);
		}
	}
	Q5_U32(0x20000cc4) = q5_millis();
}
