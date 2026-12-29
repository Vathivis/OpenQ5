#include "services.h"
#include "boundaries.h"
#include "command_support.h"
#include "config.h"
#include "gpio.h"
#include "kinematics.h"
#include "numbers.h"
#include "numeric_arithmetic.h"
#include "position.h"
#include "report.h"
#include "sd_print_state.h"
#include "single.h"
#include "single_runtime.h"
#include "state.h"
#include "thermal_extruders.h"
#include "timer_setup.h"
#include "travel.h"

#define GEOMETRY Q5_U8(Q5_CONFIG + 4)
#define BOOT_FLAGS Q5_U8(Q5_MOTION + 0x10d)

static void configure_outputs(void) {
	static const uint8_t step[] = {50, 12, 33};
	static const uint8_t direction[] = {51, 35, 30};
	static const uint8_t enable[] = {49, 13, 34};
	static const uintptr_t step_alias[] = {0x4223018c, 0x42230180, 0x42218194};
	for (unsigned i = 0; i < 3; ++i)
		q5_pin_mode(step[i], 1);
	for (unsigned i = 0; i < 3; ++i) {
		Q5_U32(step_alias[i]) = 0;
		if (Q5_U8(Q5_CONFIG + 0x121 + i) == 1)
			q5_pin_write(UINT32_MAX, 0);
	}
	for (unsigned i = 0; i < 3; ++i)
		q5_pin_mode(direction[i], 1);
	for (unsigned i = 0; i < 3; ++i) {
		q5_pin_mode(enable[i], 1);
		q5_pin_write(enable[i], !Q5_U8(Q5_CONFIG + 0xf9 + i));
	}
	// The second drivers have no assigned pins on this board.
	for (unsigned i = 0; i < 3; ++i) {
		if (Q5_U8(Q5_CONFIG + 0x121 + i) == 1) {
			q5_pin_mode(UINT32_MAX, 1);
			q5_pin_mode(UINT32_MAX, 1);
		}
	}
	static const uint8_t switches[] = {23, 31, 32, 23, 31, 62};
	for (unsigned i = 0; i < 6; ++i)
		if (Q5_ENDSTOP_ENABLED(i) == 1)
			q5_pin_mode(switches[i], 2);
	if (Q5_PROBE_ENABLED == 1)
		q5_pin_mode(32, 2);
	q5_pin_mode(65, 1);
	q5_pin_write(65, 0);
	q5_pin_mode(57, 1);
	q5_pin_write(57, 0);
	if (GEOMETRY == 1 || GEOMETRY == 2 || GEOMETRY == 8 || GEOMETRY == 9 || GEOMETRY == 10) {
		Q5_U8(Q5_MOTION + 0x114) = 0;
		Q5_U8(Q5_MOTION + 0x115) = 0;
	}
}

static void motion_defaults(void) {
	q5_reset_rotation(1);
	Q5_F32(Q5_MOTION + 0x1ac) = 50;
	Q5_U32(Q5_MOTION + 0x1b0) = 100;
	Q5_U32(Q5_MOTION + 0x1b4) = 100;
	for (int i = 2; i >= 0; --i)
		Q5_LAST_MM(i) = 0;
	for (int i = 0; i < (int8_t)Q5_U8(Q5_CONFIG + 0x74) + 3; ++i)
		Q5_U8(Q5_DUTY + i) = 0;
	Q5_F32(Q5_MOTION + 0x1b8) = 20;
	if (GEOMETRY != 3)
		Q5_F32(Q5_MOTION + 0x1bc) = 0.3f;
	for (int i = 2; i >= 0; --i)
		Q5_OFFSET(i) = 0;
	Q5_U32(Q5_MOTION + 0x130) = 5000;
	Q5_U32(Q5_MOTION + 0x120) = 1;
	Q5_U32(Q5_MOTION + 0x1cc) = 0;
	Q5_U32(Q5_MOTION + 0x1d0) = 0;
	Q5_MOTION_FLAGS = 1;
	for (unsigned i = 0; i < 3; ++i)
		Q5_U32(Q5_MOTION + 0x194 + 8*i) = Q5_U32(Q5_CONFIG + 0x80 + 4*i);
	for (unsigned i = 0; i < 3; ++i)
		Q5_U32(Q5_MOTION + 0x198 + 8*i) = Q5_U32(Q5_CONFIG + 0x8c + 4*i);
	if (GEOMETRY == 3)
		Q5_U32(Q5_MOTION + 0x148) = Q5_U32(Q5_CONFIG + 0xe4);
}

static void correction_limits(void) {
	for (unsigned i = 0; i < 4; ++i)
		Q5_PLANNED(i) = 0;
	float z = Q5_STEPS_PER_MM(2);
	for (int i = 2; i >= 0; --i)
		Q5_CURRENT(i) = 0;
	if (GEOMETRY == 3) {
		float twice = q5_float_multiply(z, 2);
		float radius = q5_int_to_float(Q5_I32(Q5_CONFIG + 0x158));
		Q5_I32(Q5_MOTION + 8) = q5_float_to_int(q5_float_multiply(0.25f, q5_float_multiply(twice, radius)));
		Q5_I32(Q5_MOTION + 12) = q5_float_to_int(q5_float_multiply(z, radius));
	} else {
		for (unsigned i = 0; i < 2; ++i) {
			float scale = Q5_STEPS_PER_MM(i);
			float span = q5_float_multiply(scale, 180);
			Q5_I32(Q5_MOTION + 0x10 + 8*i) = q5_float_to_int(q5_float_multiply(0.25f, span));
			Q5_I32(Q5_MOTION + 0x14 + 8*i) = q5_float_to_int(q5_float_multiply(scale, 10));
		}
	}
	Q5_I32(Q5_MOTION + 0x20) = q5_double_to_int(q5_double_multiply(q5_float_to_double(z), 0.5));
	Q5_I32(Q5_MOTION + 0x24) = q5_float_to_int(q5_float_multiply(z, 400));
	Q5_U8(Q5_MOTION + 0x28) = Q5_U8(Q5_MIRROR + 0x3dc) != 0;
	q5_label_int_line("zDistortionCorrection:", Q5_U8(Q5_MOTION + 0x28));
	q5_update_kinematics();
}

static void startup_home(void) {
#if defined(OPENQ5_COLD_START) || defined(OPENQ5_SIMULATED_BOARD)
	// No motion at startup, even with a retained homing request.
	return;
#else
	unsigned restore = (Q5_MOTION_FLAGS >> 5) & 1;
	q5_set_autolevel(0);
	BOOT_FLAGS |= 1;
	if (Q5_ENDSTOP_ENABLED(3) != 1 || Q5_ENDSTOP_ENABLED(4) != 1 || Q5_ENDSTOP_ENABLED(5) != 1)
		q5_error_line("Hardware setup inconsistent. Delta cannot home without max endstops.");
	q5_home_delta();
	float feed = Q5_F32(Q5_MOTION + 0xc4);
	float z = q5_float_subtract(Q5_F32(Q5_MOTION + 0x1a4), Q5_F32(Q5_MOTION + 0x12c));
	q5_move_to_real(0, 0, z, Q5_UNCHANGED, feed, 1);
	q5_update_current_position(1);
	q5_report_position("homeAxis ");
	q5_set_autolevel(restore);
#endif
}

static void printer_setup_continue(void);

// 0x16488. The print state service is outside the mapped application.
void q5_printer_setup(void) {
	BOOT_FLAGS |= 0x40;
	configure_outputs();
	q5_setup_callback();
	motion_defaults();
	q5_init_extruders();
	q5_settings_init();
	correction_limits();
	if (Q5_U8(Q5_DERIVED + 0x7e) == 1) {
		q5_delta_towers((const int32_t *)(Q5_MOTION + 0x8c), (int32_t *)(Q5_MOTION + 0xc8));
		if (q5_float_equal(Q5_F32(Q5_DERIVED + 0x74), 1))
			startup_home();
		uint8_t retract = Q5_U8(Q5_MIRROR + 0x3fc);
		if (retract)
			Q5_U8(Q5_MOTION + 0x10e) |= 2;
		else
			Q5_U8(Q5_MOTION + 0x10e) &= 0xfd;
		q5_label_int_line("Autoretract:", retract);
		q5_report_position("Printer::setup ");
	}
	q5_select_extruder(0);
	if (openq5_resume(OPENQ5_PRINT_SETUP, Q5_PRINT_STATE))
		printer_setup_continue();
}

// 0x16ad8. The caller state after the service is an independent test input.
__attribute__((used)) static void printer_setup_continue(void) {
	q5_init_timers();
	q5_pin_mode(47, 1);
	q5_pin_mode(48, 1);
	q5_pin_write(47, 1);
	q5_pin_write(48, 1);
}
