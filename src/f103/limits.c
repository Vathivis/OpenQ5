#include "limits.h"
#include "gpio.h"
#include "report.h"
#include "report_io.h"
#include "state.h"

enum { Z_MIN = 2, PROBE = 0x80 };

// Table order is X-/Y-/Z-/X+/Y+/Z+. Report bits alternate min then max.
static unsigned sensor(unsigned bit) {
	return bit / 2 + (bit & 1) * 3;
}

void q5_sample_endstops(void) {
	static const uintptr_t inputs[] = {
		0x4221013c, 0x42210130, 0x4221012c, 0x4221013c, 0x42210130, 0x42220110
	};
	uint32_t raw = 0;
	for (unsigned bit = 0; bit < 6; ++bit) {
		unsigned i = sensor(bit);
		if (Q5_ENDSTOP_ENABLED(i) == 1 && Q5_U32(inputs[i]) != Q5_U8(Q5_DERIVED + i))
			raw |= 1u << bit;
	}
	if (Q5_PROBE_ENABLED == 1) {
		if (Q5_ENDSTOP_ENABLED(Z_MIN) == 1) {
			if (raw & (1u << 4))
				raw |= PROBE;
		} else if (q5_pin_read(32) == (Q5_U8(Q5_CONFIG + 0x124) != 0)) {
			raw |= PROBE;
		}
	}
	// A contact must appear in both samples. A release takes one sample.
	Q5_PREVIOUS &= raw;
	uint32_t old = Q5_STABLE;
	Q5_STABLE = Q5_PREVIOUS;
	if (Q5_STABLE != old) {
		Q5_LATCHED |= Q5_STABLE;
		if (Q5_DEBUG & 64)
			q5_report_endstops();
	}
	Q5_PREVIOUS = raw;
}

void q5_report_endstops(void) {
	static const char *const labels[] = {"x_min:", "x_max:", "y_min:", "y_max:", "z_min:", "z_max:"};
	q5_print_text("endstops hit: ");
	for (unsigned bit = 0; bit < 6; ++bit) {
		unsigned i = sensor(bit);
		// In the Y minimum case the label tests nonzero and the value tests one.
		if (Q5_ENDSTOP_ENABLED(i) == 1 || (i == 1 && Q5_ENDSTOP_ENABLED(i))) {
			q5_print_text(labels[bit]);
			q5_print_text(Q5_ENDSTOP_ENABLED(i) == 1 && (Q5_STABLE & (1u << bit)) ? "H " : "L ");
		}
	}
	if (Q5_PROBE_ENABLED == 1) {
		q5_print_text("Z-probe state:");
		q5_print_text(Q5_PROBE_ENABLED == 1 && (Q5_STABLE & PROBE) ? "H " : "L ");
	}
	q5_newline();
}

// 0x14eb8 copies five groups of XYZ settings and initializes E separately.
void q5_load_axis_settings(void) {
	static const uint8_t src[] = {12, 32, 52, 72, 84};
	static const uint8_t dst[] = {44, 172, 76, 92, 188};
	for (unsigned group = 0; group < sizeof(src); ++group) {
		for (unsigned axis = 0; axis < 3; ++axis)
			Q5_U32(Q5_MOTION + dst[group] + 4*axis) = Q5_U32(Q5_CONFIG + src[group] + 4*axis);
		if (group == 0)
			Q5_U32(Q5_MOTION + 0x38) = 0x3f800000; // 1.0 step per mm
	}
}

void q5_clamp_destination(void) {
	if (Q5_U8(Q5_MOTION + 0x10d) & 32)
		return;
	for (unsigned axis = 0; axis < 3; ++axis) {
		if (axis == 2 && (Q5_MOTION_FLAGS & 0x60))
			continue;
		if (Q5_U8(Q5_DERIVED + 12 + axis) == 1 &&
				(int32_t)Q5_DESTINATION(axis) < (int32_t)Q5_MIN_STEPS(axis))
			Q5_DESTINATION(axis) = Q5_MIN_STEPS(axis);
	}
	for (unsigned axis = 0; axis < 3; ++axis) {
		if (axis == 2 && (Q5_MOTION_FLAGS & 0x60))
			continue;
		if (Q5_U8(Q5_DERIVED + 15 + axis) == 1 &&
				(int32_t)Q5_DESTINATION(axis) > (int32_t)Q5_MAX_STEPS(axis))
			Q5_DESTINATION(axis) = Q5_MAX_STEPS(axis);
	}
}

void q5_clear_heater_targets(void) {
	int count = (int8_t)Q5_U8(Q5_CONFIG + 0x74) + (Q5_U8(Q5_CONFIG + 0x75) == 1);
	for (int i = 0; i < count; ++i) {
		uintptr_t heater = Q5_U32(Q5_HEATERS + 4*i);
		Q5_U32(heater + 12) = 0;
		Q5_U8(Q5_DUTY + Q5_U8(heater)) = 0;
	}
	Q5_U8(0x20001745) = 255;
}

void q5_set_debug_level(uint8_t level) {
	if (level != Q5_DEBUG) {
		Q5_DEBUG = level;
		if (level & 8)
			q5_clear_heater_targets();
	}
	q5_label_int_line("DebugLevel:", level);
}

void q5_toggle_debug_echo(void) {
	q5_set_debug_level(Q5_DEBUG ^ 1);
}

void q5_toggle_debug_info(void) {
	q5_set_debug_level(Q5_DEBUG ^ 2);
}

void q5_toggle_debug_errors(void) {
	q5_set_debug_level(Q5_DEBUG ^ 4);
}

void q5_toggle_debug_dry_run(void) {
	q5_set_debug_level(Q5_DEBUG ^ 8);
}

void q5_set_fan_duty(uint8_t duty) {
	unsigned channel = Q5_U8(Q5_DERIVED + 0x31);
	uint8_t old = Q5_U8(Q5_DUTY + channel);
	if (old == duty)
		return;
	if (!Q5_U8(0x2000a22a) && duty > old && duty < 85)
		Q5_U8(0x2000a22a) = old ? 2 : 8;
	Q5_U8(Q5_DUTY + channel) = duty;
}

void q5_report_printer_mode(void) {
	static const char *const modes[] = {"PrinterMode:FFF", "PrinterMode:Laser", "PrinterMode:CNC"};
	unsigned mode = Q5_U8(Q5_MOTION + 0x111);
	if (mode < 3)
		q5_output(modes[mode]);
}
