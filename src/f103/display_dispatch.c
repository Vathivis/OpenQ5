#include "display_dispatch.h"
#include "boundaries.h"
#include "sd_print_state.h"
#include "display_dispatch_io.h"
#include "display_action_time.h"
#include "display_edit.h"
#include "display_menu.h"
#include "config.h"
#include "interrupts.h"
#include "limits.h"
#include "position.h"
#include "report.h"
#include "services.h"
#include "thermal_targets.h"
#include "thermal_targets_io.h"
#ifdef OPENQ5_PANEL_TEMPERATURES
#include "panel_temperature.h"
#endif

enum {
	TOOL_COUNT = MACHINE + 0x74, HAS_BED = MACHINE + 0x75,
	POSITION = 0x20001ff0, UPPER = 0x200020ac, LOWER = 0x200020b0,
	FLAGS = 0x200027e8, POINT = FLAGS + 1, LIFT = FLAGS + 2, TIMEOUT = FLAGS + 4
};
#define REPORT(token) ((const char *)(uintptr_t)(token))
#define AXIS(group, i) Q5_F32((group) + 4 * (i))

static void move_axis(int axis, int count, float feed, int wait) {
	q5_relative_move(axis == 0 ? count : 0, axis == 1 ? count : 0,
		axis == 2 ? count : 0, axis == 3 ? count : 0, feed, wait, 1);
}

static int to_steps(int axis, float distance) {
	return q5_float_to_int(q5_float_multiply(distance, AXIS(STEPS, axis)));
}

static void jog(int axis) {
	const float epsilon = 0x1.47ae16p-7f;
	float distance = Q5_F32(Q5_UI + 0x80);
	int count = to_steps(axis, distance);
	// The accumulator records the request before the limit checks.
	Q5_U32(FLAGS + 8 + 4 * axis) += (unsigned)count;
	float low = Q5_F32(LOWER + 8 * axis);
	float high = Q5_F32(UPPER + 8 * axis);
	float current = AXIS(POSITION, axis);
	float gap = q5_float_subtract(current, low);
	if (gap >= epsilon && gap < __builtin_fabsf(distance))
		count = to_steps(axis, distance > 0 ? gap : q5_float_subtract(low, current));
	int move = 1;
	if (__builtin_fabsf(gap) < epsilon) {
		if (count < 0)
			count = 0;
	} else if (__builtin_fabsf(q5_float_subtract(current, high)) < epsilon) {
		if (count > 0)
			count = 0;
	} else {
		move = current > low && current < high;
	}
	if (move)
		move_axis(axis, count, AXIS(FEED, axis), 1);
	q5_report_position(REPORT(0x08079ccc + 24 * axis));
	q5_save_resume_position();
}

static void home(int action) {
	int x = action == 1021 || action == 1022;
	int y = action == 1021 || action == 1023;
	int z = action == 1021 || action == 1024;
	if (Q5_U8(MACHINE + 4) == 3)
		q5_home_axes(x, y, z);
	else
		q5_home_cartesian(x, y, z);
	q5_report_position(REPORT(0x08079ca8));
}

static void level_next(int increment) {
	if (Q5_U8(LIFT) == 1) {
		Q5_U8(LIFT) = 0;
		q5_move_to_real(AXIS(POSITION, 0), AXIS(POSITION, 1), 0, Q5_UNCHANGED, 0, 1);
		q5_wait_motion();
	}
	int point = (int8_t)(Q5_U8(POINT) + increment);
	if (increment > 0 && point >= 24)
		point = 0;
	else if (increment < 0 && point < 1)
		point = 24;
	if (point == 0 || point == 4 || point == 20 || point == 24)
		point += increment;
	Q5_U8(POINT) = point;
	q5_level_point((int8_t)point, 0);
}

static void set_temperatures(float nozzle, float bed) {
	q5_set_hotend_target(nozzle, 0, 0, 0);
	if ((int8_t)Q5_U8(TOOL_COUNT) >= 2)
		q5_set_hotend_target(nozzle, 1, 0, 0);
	if ((int8_t)Q5_U8(TOOL_COUNT) >= 3)
		q5_set_hotend_target(nozzle, 2, 0, 0);
	if (Q5_U8(HAS_BED) == 1)
		q5_set_bed_target(bed, 0);
}

static void apply_tool(int live) {
	int tool = (int8_t)Q5_U8(Q5_UI + 0x6c);
	float target = AXIS(Q5_UI + (live ? 0x40 : 0x4c), tool);
	q5_set_hotend_target(target, (uint8_t)tool, 0, 0);
}

static void edit_temperature(int action, int delta) {
	int bed = action == 1121;
	if ((bed && Q5_U8(HAS_BED) != 1) || (action == 1123 && (int8_t)Q5_U8(TOOL_COUNT) < 2))
		return;
	uintptr_t target = bed ? 0x200016d8 : action == 1122 ? 0x20001360 : 0x200013fc;
	float limit = Q5_F32(bed ? BED_MAX : TOOL_MAX);
	int value = q5_float_to_int(Q5_F32(target));
	if (action != 1123 && value < 0)
		value = 0;
	value = (int)((unsigned)value + (unsigned)delta);
	if (value == 1)
		value = 0;
	if (value < 0)
		value = 0;
	else if (limit < q5_int_to_float(value))
		value = q5_float_to_int(limit);
	if (bed)
		q5_set_bed_target(q5_int_to_float(value), 0);
	else
		q5_set_hotend_target(q5_int_to_float(value), action - 1122, 0, 0);
}

static void select_tool(int tool) {
	if (tool && (int8_t)Q5_U8(TOOL_COUNT) <= tool)
		return;
	q5_select_extruder(tool);
	if (tool < 2) {
		uintptr_t reading = Q5_U32(TOOL) + 56;
		float current = Q5_F32(reading);
#ifdef OPENQ5_PANEL_TEMPERATURES
		Q5_F32(Q5_UI + 0x34 + 4 * tool) = q5_int_to_float(openq5_panel_degrees(current));
#else
		float fraction = q5_float_subtract(current, q5_int_to_float(q5_float_to_int(current)));
		if (fraction >= 0.5f)
			Q5_F32(reading) = q5_float_add(current, 1);
		Q5_U32(Q5_UI + 0x34 + 4 * tool) = Q5_U32(reading);
#endif
	}
}

static void edit_time(uintptr_t slot, int delta) {
	uint32_t seconds = Q5_U32(slot) / 1000 * 1000;
	uint32_t change = 60000u * delta;
	uint32_t value = delta < 0 && seconds < 0u - change ? 0 : seconds + change;
	Q5_U32(slot) = value > 10080000 ? 10080000 : value;
}

static void edit_percent(int action, int delta) {
	if (action == 1055) {
		int old = Q5_I32(0x200020c8);
		int value = (int)((unsigned)old + (unsigned)delta);
		if (delta < 0 && old < (int)(25u - delta))
			value = 25;
		q5_set_speed(bounded(value, 25, 500));
	} else {
		unsigned old = Q5_U32(0x200020cc);
		unsigned value = old + (unsigned)delta;
		if (delta < 0 && old < 25u - delta)
			value = 25;
		Q5_U32(0x200020cc) = value < 25 ? 25 : value > 500 ? 500 : value;
		q5_label_int_line(REPORT(0x080724e8), Q5_I32(0x200020cc));
	}
}

void q5_ui_action(uintptr_t context, int action, int delta) {
	(void)context;
	switch (action) {
	case 100: case 101: case 102: case 103:
	case 104: case 105: case 106: case 107: {
		int axis = (action - 100) / 2;
		float steps = AXIS(STEPS, axis);
		float feed = axis == 3 ? 2 : AXIS(JOG_FEED, axis);
		move_axis(axis, q5_float_to_int(action & 1 ? -steps : steps), feed, 0);
		break;
	}
	case 108: case 109:
		apply_tool(Q5_U8(0x20009a24));
		break;
	case 110: case 111:
		if (Q5_U8(HAS_BED) == 1) {
			int live = action == 110 && Q5_U8(0x20009a24);
			q5_set_bed_target(Q5_F32(Q5_UI + (live ? 0x48 : 0x54)), 0);
		}
		break;
	case 112: case 113:
		q5_set_fan(Q5_U8(Q5_UI + 0x71), 0);
		break;
	case 1004: case 1097:
		q5_m112_notify();
		break;
	case 1005: case 1006: case 1007:
		jog(action - 1005);
		break;
	case 1008: {
		float distance = q5_int_to_float((int8_t)Q5_U8(Q5_UI + 0x7b));
		float speed = q5_int_to_float((int8_t)Q5_U8(Q5_UI + 0x7c));
		q5_probe_move(0, 0, 0, to_steps(3, distance), speed, 1, 0, 1);
		q5_report_position(REPORT(0x08079d68));
		break;
	}
	case 1014: case 1015: case 1108:
		Q5_U8(FLAGS) |= action == 1014 ? 1 : action == 1015 ? 2 : 4;
		break;
	case 1016: case 1017:
		if (!openq5_resume(action == 1016 ? OPENQ5_UI_REMOVE : OPENQ5_UI_MOUNT, Q5_PRINT_STATE))
			return;
		break;
	case 1018: case 1019: case 1020: {
		int axis = action - 1018;
		move_axis(axis, to_steps(axis, q5_int_to_float(delta)), AXIS(JOG_FEED, axis), 1);
		q5_report_position(REPORT(0x08079d14 + 28 * axis));
		break;
	}
	case 1021: case 1022: case 1023: case 1024:
		home(action);
		break;
	case 1032: case 1033: case 1034: case 1035:
	case 1036: case 1037: case 1038: case 1039:
	case 1041: case 1042: case 1043: case 1044: case 1045: case 1046:
	case 1047: case 1048: case 1049:
		edit_axis(action, delta);
		break;
	case 1050: case 1051: case 1052: case 1053: case 1054:
		q5_set_fan(action == 1054 ? 255 : (action - 1050) * 64, 0);
		break;
	case 1055: case 1096:
		edit_percent(action, delta);
		break;
	case 1056: case 1112:
		edit_time(action == 1056 ? 0x20000ccc : 0x20000cc8, delta);
		break;
	case 1058: case 1059: case 1060: case 1061: case 1062: case 1063: case 1064:
	case 1065: case 1066: case 1067: case 1068: case 1069: case 1070: case 1071:
	case 1100: case 1101:
		edit_tool(action, delta);
		break;
	case 1073:
		q5_set_g92_offsets(0, 0, 0);
		break;
	case 1079:
		set_temperatures(180, 60);
		break;
	case 1080:
		set_temperatures(0, 0);
		break;
	case 1081:
		if (Q5_U8(HAS_BED) == 1)
			q5_set_bed_target(0, 0);
		break;
	case 1082: case 1083: case 1084:
		if (action == 1082 || (int8_t)Q5_U8(TOOL_COUNT) > action - 1082)
			q5_set_hotend_target(0, action - 1082, 0, 0);
		break;
	case 1091:
		q5_stop_machine(1);
		break;
	case 1092:
		Q5_U32(0x20001fb0) = 0;
		break;
	case 1093:
		Q5_U8(0x20002023) = !Q5_U8(0x20002023);
		break;
	case 1095:
		set_temperatures(240, 110);
		break;
	case 1098:
		q5_m112_callback();
		break;
	case 1099:
		q5_output(REPORT(0x08079cbc));
		break;
	case 1106:
		q5_set_fan((int)(Q5_U8(0x2000ce08 + Q5_U8(0x2000a5d5)) + 3u * delta), 0);
		break;
	case 1109: case 1110: {
		Q5_U8(0x20002025) |= 0x20;
		float distance = action == 1109 ? Q5_F32(Q5_UI + 0x80) : q5_int_to_float(delta);
		move_axis(2, to_steps(2, distance), AXIS(action == 1109 ? FEED : JOG_FEED, 2), 1);
		if (action == 1109)
			q5_report_position(REPORT(0x08079cfc));
		Q5_U8(0x20002025) &= ~0x20;
		break;
	}
	case 1111: {
		Q5_U32(0x20000cc4) = q5_millis();
		int old = (int16_t)Q5_U16(0x2000202e);
		if (delta > 0 && old < 126)
			Q5_U16(0x2000202e) = old + 1;
		else if (delta <= 0 && old > -126)
			Q5_U16(0x2000202e) = old - 1;
		break;
	}
	case 1121: case 1122: case 1123:
		edit_temperature(action, delta);
		break;
	case 1128: case 1129: case 1130:
		select_tool(action - 1128);
		break;
	case 1150:
		q5_toggle_debug_echo();
		break;
	case 1151:
		q5_toggle_debug_info();
		break;
	case 1152:
		q5_toggle_debug_errors();
		break;
	case 1153:
		q5_toggle_debug_dry_run();
		if (Q5_U8(0x20002027) & 8)
			set_temperatures(0, 0);
		break;
	case 4012:
		q5_update_current_position(0);
		Q5_F32(0x200020bc) = q5_float_subtract(Q5_F32(0x200020bc), AXIS(POSITION, 2));
		Q5_U32(0x20001fac) = 0;
		q5_update_kinematics();
		q5_update_current_position(1);
		q5_report_suffix(REPORT(0x08072a40), Q5_F32(0x200020bc), 2);
		q5_settings_store(0);
		q5_output(REPORT(0x080725b8));
		break;
	case 5000: case 5001:
		q5_set_speed(Q5_I32(Q5_UI + 0x1e4));
		break;
	case 5002: case 5003:
		q5_set_flow(Q5_I32(Q5_UI + 0x1e8));
		break;
	case 5004: case 5005:
		move_axis(2, to_steps(2, Q5_F32(Q5_UI + 0x214)), AXIS(FEED, 2), 1);
		break;
	case 5006: case 5007:
		apply_tool(0);
		q5_set_bed_target(Q5_F32(Q5_UI + 0x54), 0);
		if (action == 5007)
			q5_set_fan(255, 0);
		break;
	case 5008: case 5009:
		level_next(action == 5008 ? 1 : -1);
		break;
	case 5010:
		q5_level_raise(Q5_F32(FLAGS + 24));
		break;
	case 5011:
		q5_level_lower(Q5_F32(FLAGS + 24));
		break;
	case 5012:
		q5_level_record(AXIS(POSITION, 0), AXIS(POSITION, 1), Q5_F32(FLAGS + 20));
		Q5_U8(LIFT) = 1;
		Q5_U32(FLAGS + 20) = 0;
		break;
	}
	display_action_time();
}
