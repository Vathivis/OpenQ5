#include "boundaries.h"
#ifdef OPENQ5_STOP_GUARD
#include "simulated_stop.h"
#endif
#include "command_io.h"
#include "command_support.h"
#include "config.h"
#include "correction.h"
#ifdef OPENQ5_HOLD_RECOVERY
#include "display_dialog.h"
#endif
#ifdef OPENQ5_PROTECT_RECOVERY_MEDIA
#include "card_job.h"
#endif
#ifdef OPENQ5_GUARD_SELECTION
#include "display_home.h"
#endif
#ifdef OPENQ5_FILE_PANEL
#include "command_queue.h"
#include "inspection_panel.h"
#endif
#include "display_job.h"
#include "display_menu.h"
#include "display_navigation.h"
#include "display_print.h"
#include "display_print_page.h"
#include "gpio.h"
#include "interrupts.h"
#include "kinematics.h"
#include "limits.h"
#include "linear_move.h"
#include "numbers.h"
#include "numeric_arithmetic.h"
#include "numeric_convert.h"
#include "position.h"
#include "probe.h"
#include "pwm.h"
#include "report.h"
#include "runtime.h"
#include "sd_config_report.h"
#include "settings.h"
#include "settings_report.h"
#include "single.h"
#include "single_runtime.h"
#include "state.h"
#include "stop.h"
#include "thermal_channels.h"
#include "thermal_extruders.h"
#include "thermal_periodic.h"
#include "thermal_report.h"
#include "thermal_targets.h"
#include "thermal_tune.h"
#include "thermal_usage.h"
#include "tool_control.h"
#include "transfer_helpers.h"
#include "travel.h"

#define TOOL_COUNT ((int8_t)Q5_U8(Q5_CONFIG + 0x74))
#define BED_ENABLED Q5_U8(Q5_CONFIG + 0x75)
#define TOOL(i) (Q5_EXTRUDERS + (i)*Q5_EXTRUDER_BYTES)
#define ACTIVE Q5_U32(Q5_HEATERS + 0x24)
#define STAMP Q5_U32(0x20000cc4)
#define FEED Q5_F32(Q5_MOTION + 0x1ac)
#define HEIGHT Q5_F32(Q5_MOTION + 0x1a4)
#define EXTRA_FLAGS Q5_U8(Q5_MOTION + 0x10e)
#define GRID ((Q5Correction *)Q5_MOTION)
#define CARD_STATE Q5_PRINT_STATUS
#define CARD_NAME Q5_PRINT_STATE->path
#define FAN_SPEED Q5_U8(0x2000202a)
#define FAN_OVERRIDE Q5_U8(0x20002029)

enum { X = 8, Y = 16, Z = 32, E = 64, F = 256, T = 512, S = 1024, P = 2048, TEXT = 0x8000 };

// Keep the request visible for inspection. The default response stops
// here. An emulator can supply the post-call state and resume the caller.
static __attribute__((used, noinline, optnone)) void card_request(
		Q5PrintState *state, const char *path, int mode, unsigned command) {
	OpenQ5CardCommand request = {state, path, mode, command};
	if (!openq5_resume(OPENQ5_CARD_COMMAND, &request))
		__builtin_trap();
}

static void selected_file(void);
static void print_transition(int start);

static void card_command(Q5Command *command) {
	int text = command->fields & TEXT;
	const char *path = 0;
	unsigned number = command->m;
#ifdef OPENQ5_GUARD_SELECTION
	unsigned page = Q5_U8(Q5_MENU_ID);
	char folder[sizeof(CARD_NAME)];
	int confirming = page == 21 && Q5_U8(Q5_DIALOG) == 1;
#ifdef OPENQ5_SIMULATED_BOARD
	if ((number == 24 && (!Q5_PRINT_STATE->file.volume || Q5_PRINT_STATE->active)) ||
			(number == 25 && !Q5_PRINT_STATE->active)) {
		q5_error_line("SD request failed");
		return;
	}
	if (number == 22 && openq5_job_busy(Q5_PRINT_STATE)) {
		openq5_request_stop();
		openq5_finish_stop();
	}
#endif
#ifdef OPENQ5_INSPECTION_PANEL
	// The panel can stop an inspection after the receiver published
	// the command but before this dispatch in the same foreground pass.
	if (Q5_COMMAND_QUEUE->fatal) {
		q5_error_line("Inspection stopped. Reset required");
		return;
	}
#endif
#ifdef OPENQ5_FILE_PANEL
	// A new serial reader would bypass the visible file choice or
	// replace a result before the operator acknowledges it.
	int pause = number == 25 && Q5_PRINT_STATE->active;
	int resume = number == 24 && Q5_PRINT_STATUS == 2;
	if ((page == 1 && ((number == 24 && !Q5_PRINT_STATE->file.volume) || number == 25)) ||
			(page == 2 && number == 24) || (page == 3 && !pause && !resume &&
			number != 20 && number != 22 && number != 27)) {
		// A refused upload can still send heat and motion commands.
		// Discard its serial lines through M29, keeping the open reader.
		if (number == 28 && text)
			openq5_decline_upload(Q5_PRINT_STATE);
		q5_error_line("SD request failed");
		return;
	}
#ifdef OPENQ5_INSPECTION_PANEL
	if (number == 22 && openq5_job_busy(Q5_PRINT_STATE))
		openq5_finish_inspection(1);
#endif
#endif
	// M32 can start a different file behind the browser. With no reader,
	// M24 clears the mounted flag. An idle M25 leaves for the pause screen.
	if (page == 2 && (number == 32 || (number == 24 && !Q5_PRINT_STATE->file.volume) ||
			(number == 25 && !Q5_PRINT_STATE->active))) {
		q5_error_line("SD request failed");
		return;
	}
	// Reject before the mapped continuation can replace the caption,
	// switch pages or start a different open handle. A rejected upload
	// must still consume its data through M29.
	if (confirming && number != 20 && number != 22 && number != 27) {
		if (number == 28 && text)
			openq5_decline_upload(Q5_PRINT_STATE);
		q5_error_line("SD request failed");
		return;
	}
	if (number == 22 && (confirming || page == 2)) {
		// Invalidate both the visible controls and the cached directory
		// before releasing the card. M21 cannot revive the old choice.
		q5_menu_clear();
		Q5PrintState *job = Q5_PRINT_STATE;
		job->rows = 0;
		job->browser_cursor = job->browser_count = 0;
		q5_clear_bytes(job->names, sizeof(job->names));
		q5_clear_bytes(job->types, sizeof(job->types));
		job->path[0] = 0;
		Q5_U8(0x20002268) = 0;
		q5_menu_01();
	}
#endif
#ifdef OPENQ5_HOLD_RECOVERY
	// M23 replaces the saved name and M24 resets the clock before the
	// request. M25 can switch the page. A new job can overwrite the
	// recovery record while its old path is still in EEPROM.
	if (Q5_U8(Q5_MENU_ID) == 21 && Q5_U8(Q5_DIALOG) == 2) {
		int refuse = number == 24 || number == 25 || (text && (number == 23 || number == 32));
#ifdef OPENQ5_PROTECT_RECOVERY_MEDIA
		// A second file name can also refer to the saved file. Do not
		// open any writer or delete a file until the operator decides.
		if (text && (number == 28 || number == 30)) {
			if (number == 28)
				openq5_decline_upload(Q5_PRINT_STATE);
			refuse = 1;
		}
#endif
		if (refuse) {
			q5_error_line("SD request failed");
			return;
		}
	}
#endif
	switch (number) {
	case 20:
		if (CARD_STATE)
			return;
		path = text && command->text[1] == ':' ? command->text : "1:";
		break;
	case 23:
		if (!text)
			return;
#ifdef OPENQ5_GUARD_SELECTION
		// The folder and the temporary M23 name use the same buffer.
		// Keep the directory until the operator leaves the file list.
		if (page == 2)
			q5_copy_bytes(folder, CARD_NAME, sizeof(folder));
#endif
		q5_clear_bytes(CARD_NAME, sizeof(CARD_NAME));
		if (!q5_string_find((const uint8_t *)command->text, (const uint8_t *)"1:"))
			q5_string_copy(CARD_NAME, "1:/");
		q5_string_append(CARD_NAME, command->text);
#ifdef OPENQ5_GUARD_SELECTION
		// Expanding the argument in the receiver's 96-byte buffer can
		// overwrite the accepted line number. Keep the original text.
		path = CARD_NAME;
#else
		q5_string_copy((char *)command->text, CARD_NAME);
		path = command->text;
#endif
		break;
	case 24:
		if (CARD_STATE == 2)
			Q5_U8(0x200027e8) |= 2;
		else
			q5_print_time_reset();
		break;
	case 25:
		if (CARD_STATE == 1)
			Q5_U8(0x200027e8) |= 1;
		break;
	case 28:
	case 30:
	case 32:
		if (!text)
			return;
		path = command->text;
		break;
	}
	card_request(Q5_PRINT_STATE, path, 0, number);
	if (number == 23) {
		selected_file();
#ifdef OPENQ5_GUARD_SELECTION
		if (page == 2)
			q5_copy_bytes(CARD_NAME, folder, sizeof(folder));
#endif
	} else if (number == 24 || number == 25)
		print_transition(number == 24);
#if defined(OPENQ5_SIMULATED_BOARD) && !defined(OPENQ5_SIMULATED_PANEL)
	if (page == 1 && (number == 24 || number == 25 || number == 32))
		q5_home_message();
#endif
#ifdef OPENQ5_FILE_PANEL
	if (page == 1 && (number == 24 || number == 32) && Q5_PRINT_STATE->active) {
		q5_menu_clear();
		q5_menu_03();
	} else if (page == 3 && (pause || resume)) {
		openq5_panel_pause(!Q5_PRINT_STATE->active);
	}
#endif
}

// Separate entry points for the application code after the unavailable calls.
// 0x12d4a
static __attribute__((used)) void selected_file(void) {
	q5_string_copy((char *)0x20002268, CARD_NAME);
}

// 0x12d82 and 0x12dc0
static __attribute__((used)) void print_transition(int start) {
	if (!Q5_PRINT_STATE->mounted)
		return;
#if defined(OPENQ5_INSPECT_JOB) || defined(OPENQ5_SIMULATED_BOARD)
	// The independent displays update their own status after the
	// request. They do not have the ordinary print or pause pages.
	if (start)
		q5_print_time_start();
	else
		q5_print_time_stop();
	return;
#endif
	q5_menu_clear();
	if (start) {
		q5_print_time_start();
		q5_menu_03();
	} else {
		q5_print_time_stop();
		q5_menu_06();
	}
}

static int protected_pin(int pin) {
	static const int8_t sensitive[] = {
		0, 1, 50, 51, 49, 23, 23, 12, 35, 13, 31, 31, 33, 30, 34, 32, 62,
		-1, -1, 57, 58, 65, 17, 26, 29, 1, 0, 70,
#ifdef OPENQ5_STOP_GUARD
		// PWM on these pins can reprogram TIM4 or TIM2. The TIM5
		// channel on pin 58 is already in the original list.
		4, 5, 6, 7, 59, 60, 61,
		// PC0 and PC1 are the ADC inputs. Both aliases of PB10
		// and PB11 belong to USART3. Pin 70 above is PB11.
		54, 55, 71, 87, 88
#endif
	};
	int blocked = pin < 0;
	for (unsigned i = 0; i < sizeof(sensitive); ++i)
		if (sensitive[i] == pin)
			blocked = 1;
	return blocked;
}

static void output_pin(const Q5Command *command) {
	if (!(command->fields & P))
		return;
	int pin = command->p;
#ifdef OPENQ5_STOP_GUARD
	if ((unsigned)pin >= Q5_PIN_COUNT) {
		q5_error_line("M42 pin out of range");
		return;
	}
#endif
	if (protected_pin(pin)) {
		q5_error_line("Pin can not be set by M42, is in sensitive pins! ");
	} else if (!(command->fields & S)) {
		q5_output_mode(pin, 2);
		q5_label_int(" to ", pin);
		q5_label_int_line(" is ", q5_read_input(pin));
	} else if ((uint32_t)command->s > 255) {
		q5_error_line("Illegal S value for M42");
	} else {
		q5_output_mode(pin, 1);
		q5_write_output(pin, command->s);
		q5_write_pwm(pin, command->s);
		q5_label_int("Set output: ", pin);
		q5_label_int_line(" to ", command->s);
	}
}

static void set_axes(const Q5Command *command, uintptr_t target, unsigned count) {
	float request[] = {command->x, command->y, command->z, command->e};
	for (unsigned i = 0; i < count; ++i)
		if (command->fields & (X << i))
			Q5_F32(target + 4*i) = request[i];
}

static void motor_pins(unsigned fields, int restore) {
	static const uint8_t pins[] = {49, 13, 34};
	for (unsigned i = 0; i < 3; ++i) {
		if (fields & (X << i)) {
			uint8_t level = Q5_U8(Q5_CONFIG + 0xf9 + i);
			q5_pin_write(pins[i], restore ? level : !level);
			(void)Q5_U8(Q5_CONFIG + 0x121 + i);
		}
	}
}

static void timed_disable(const Q5Command *command) {
	uint32_t duration = command->fields & S ? 1000u*command->s : 10000;
	motor_pins(command->fields, 0);
	uint32_t end = q5_millis() + duration;
	while (end - q5_millis() < 100000u) {
		q5_idle_service();
#ifdef OPENQ5_STOP_GUARD
		if (openq5_stopped())
			return;
#endif
	}
	motor_pins(command->fields, 1);
}

static int watch(const Q5Command *command) {
	return (command->fields & F) && !(q5_float_reverse_flags(command->f, 0) & 0x20000000u);
}

static int selected_tool(const Q5Command *command) {
	return (command->fields & T) && command->tool < TOOL_COUNT;
}

// M104 can optionally wait for pending moves. M109 always drains them
// before it reads the tool ID, and waits for the requested temperature.
static void hotend(const Q5Command *command, int wait) {
	if (TOOL_COUNT > 0) {
		if (q5_report_heater_error())
			return;
		STAMP = q5_millis();
		if (Q5_DEBUG & 8)
			return;
		if (wait || (command->fields & P) || ((command->fields & S) && !command->s))
			q5_wait_motion();
		if (command->fields & S) {
			int tool = Q5_U8(ACTIVE);
			if (selected_tool(command))
				tool = wait ? Q5_U8(TOOL(command->tool)) : command->tool;
			q5_set_hotend_target(q5_int_to_float(command->s), tool, watch(command), wait);
		}
	}
	if (wait)
		STAMP = q5_millis();
}

static void bed(const Q5Command *command) {
	if (q5_report_heater_error())
		return;
	STAMP = q5_millis();
	if (!(Q5_DEBUG & 8) && (command->fields & S))
		q5_set_bed_target(q5_int_to_float(command->s), watch(command));
}

// M190 exits immediately inside the five-degree band. Otherwise it waits
// only while the measured value plus half a degree is below the target.
static void wait_bed(const Q5Command *command) {
	if (BED_ENABLED == 1) {
		if (Q5_DEBUG & 8)
			return;
		q5_wait_motion();
		if (BED_ENABLED == 1) {
			if (command->fields & S)
				q5_set_bed_target(q5_int_to_float(command->s), watch(command));
			float target = Q5_F32(Q5_BED + 12), current = Q5_F32(Q5_BED + 8);
			if (__builtin_fabsf(q5_float_subtract(current, target)) < 5)
				return;
			uint32_t report = q5_millis();
			for (;;) {
				target = Q5_F32(Q5_BED + 12);
				double measured = q5_double_add(q5_float_to_double(Q5_F32(Q5_BED + 8)), 0.5);
				if ((q5_double_compare(measured, q5_float_to_double(target)) & Q5_FLAG_C) || target <= 25)
					break;
				if (q5_millis() - report > 1000) {
					q5_report_temperature(0);
					STAMP = report = q5_millis();
				}
				q5_periodic_service();
#ifdef OPENQ5_STOP_GUARD
				if (openq5_stopped())
					return;
#endif
				q5_report_busy(3);
				if (Q5_U8(0x2000cd6d)) {
					Q5_U8(0x2000cd6d) = 0;
					break;
				}
			}
		}
	}
	STAMP = q5_millis();
}

static void wait_heaters(void) {
	int bed_count = BED_ENABLED == 1;
	for (int i = 0; i < TOOL_COUNT + bed_count; ++i)
		q5_wait_heater(Q5_U32(Q5_HEATERS + 4*i));
}

static void fan(const Q5Command *command, int on) {
	if (on && (EXTRA_FLAGS & 8))
		return;
	if (!(command->fields & P) || command->p != 1) {
		int speed = on ? (command->fields & S ? command->s : 255) : 0;
		if (FAN_SPEED != speed) {
			if (speed < 0)
				speed = 0;
			if (speed > 255)
				speed = 255;
			FAN_SPEED = speed;
			if (!Q5_U32(0x20000ce0)) {
				if (!FAN_OVERRIDE) {
					for (unsigned i = 0; i < 8; ++i)
						Q5_U8(0x20000008 + i*0x198) = speed;
				}
				q5_set_fan_duty(speed);
			}
			q5_label_int_line("Fanspeed:", speed);
		}
	}
	// The panel takes the raw byte, even when P1 bypassed fan control.
	Q5_U8(Q5_UI + 0x71) = on ? command->s : 0;
}

static void debug(const Q5Command *command) {
	if (command->fields & S)
		q5_set_debug_level(command->s);
	if (command->fields & P) {
		uint32_t mask = command->p;
		q5_set_debug_level(command->p >= 1 ? Q5_DEBUG | mask : Q5_DEBUG & ~(0u - mask));
	}
	if (Q5_DEBUG & 8) {
		if (TOOL_COUNT < 2)
			q5_set_hotend_target(0, 0, 0, 0);
		else
			for (int i = 0; i < TOOL_COUNT; ++i)
				q5_set_hotend_target(0, i, 0, 0);
		if (BED_ENABLED)
			q5_set_bed_target(0, 0);
	}
}

static void diameter(const Q5Command *command) {
	int tool = selected_tool(command) ? command->tool : Q5_U8(ACTIVE);
	float value = command->extra & 8 ? command->argument : command->extra & 4 ? command->r : 0;
	Q5_F32(TOOL(tool) + 0x94) = value;
	if (tool == Q5_U8(ACTIVE))
		q5_set_flow(Q5_I32(Q5_MOTION + 0x1b4));
	if (q5_float_equal(value, 0)) {
		q5_label_int_line("Disabled volumetric extrusion for extruder ", tool);
	} else {
		q5_label_int("Set volumetric extrusion for extruder ", tool);
		q5_report_suffix(" to ", value, 2);
	}
}

static void set_pid(const Q5Command *command) {
	uintptr_t heater = ACTIVE + 0x30;
	if (command->fields & S) {
		if (command->s < 0)
			return;
		if (command->s < TOOL_COUNT)
			heater = TOOL(command->s) + 0x30;
		else if (BED_ENABLED == 1)
			heater = Q5_BED;
		else
			return;
	}
	set_axes(command, heater + 0x1c, 3);
	q5_heater_integral_limits(heater);
}

static void tune_pid(const Q5Command *command) {
	int target = command->fields & S ? command->s : 150;
	int channel = command->fields & P ? command->p : 0;
	int cycles = command->extra & 4 ? q5_float_to_int(command->r) : 5;
	int last = TOOL_COUNT - (BED_ENABLED != 1);
	if (channel > last)
		channel = last;
	if (channel < 0)
		channel = 0;
	q5_pid_autotune(Q5_U32(Q5_HEATERS + 4*channel), q5_int_to_float(target), channel, cycles,
		(command->fields & X) != 0);
}

static void set_jerk(const Q5Command *command) {
	if (command->fields & X)
		Q5_F32(0x200020d0) = command->x;
	if (command->fields & E) {
		Q5_F32(ACTIVE + 0x20) = command->e;
		q5_select_extruder(Q5_U8(ACTIVE));
	}
	if (Q5_U8(Q5_CONFIG + 4) == 3) {
		q5_report_suffix("Jerk:", Q5_F32(0x200020d0), 2);
	} else {
		if (command->fields & Z)
			Q5_F32(0x200020d4) = command->z;
		q5_report_prefix("Jerk:", Q5_F32(0x200020d0), 2);
		q5_report_suffix(" ZJerk:", Q5_F32(0x200020d4), 2);
	}
}

static void wait_pin(const Q5Command *command) {
	if ((command->fields & (S | P)) != (S | P))
		return;
#ifdef OPENQ5_STOP_GUARD
	// An invalid read returns zero. Waiting for high would never finish.
	if ((uint32_t)command->p >= Q5_PIN_COUNT) {
		q5_error_line("M226 pin out of range");
		return;
	}
	if (command->fields & X) {
		// In the simulation, configure only the pin that will be read.
		// The stock caller uses the requested state as the pin number.
		if ((uint32_t)command->s > 1 || protected_pin(command->p)) {
			q5_error_line("M226 pin setup refused");
			return;
		}
		q5_pin_mode(command->p, q5_float_equal(command->x, 0) ? 0 : 2);
	}
#else
	if (command->fields & X)
		q5_pin_mode(command->s, q5_float_equal(command->x, 0) ? 0 : 2);
#endif
	do {
		q5_periodic_service();
#ifdef OPENQ5_STOP_GUARD
		if (openq5_stopped())
			return;
#endif
		q5_report_busy(3);
	} while (q5_pin_read(command->p) != (command->s != 0));
}

static void adjust_height(void) {
	HEIGHT = q5_float_subtract(HEIGHT, Q5_CURRENT(2));
	Q5_PLANNED(2) = 0;
	q5_update_kinematics();
	if (Q5_U8(Q5_DERIVED + 0x7e) == 1)
		q5_delta_towers((const int32_t *)(Q5_MOTION + 0x8c), (int32_t *)(Q5_MOTION + 0xc8));
	q5_update_current_position(0);
	q5_report_suffix("Printer height:", HEIGHT, 2);
	q5_settings_store(0);
	q5_output("EEPROM updated");
	q5_report_position("M251 ");
}

// M665 processes only the first of I, the extended argument and R. Each
// selected tower adjustment is then applied to its saved value separately.
static void delta_settings(const Q5Command *command) {
	if (command->extra & 1) {
		Q5_F32(0x20001cd4) = q5_float_add(command->i, Q5_F32(0x20001cd4));
		q5_nv_float(0x7c5, Q5_F32(0x20001cd4));
	} else if (command->extra & 8) {
		Q5_F32(Q5_CONFIG + 0xb4) = q5_float_add(command->argument, Q5_F32(Q5_CONFIG + 0xb4));
		q5_nv_float(0x371, Q5_F32(Q5_CONFIG + 0xb4));
		q5_settings_store(0);
	} else if (command->extra & 4) {
		Q5_F32(Q5_CONFIG + 0xe4) = q5_float_add(command->r, Q5_F32(Q5_CONFIG + 0xe4));
		q5_nv_float(0x734, Q5_F32(Q5_CONFIG + 0xe4));
		Q5_F32(0x20002060) = Q5_F32(Q5_CONFIG + 0xe4);
		q5_nv_float(0x375, Q5_F32(0x20002060));
		q5_update_kinematics();
		q5_settings_store(0);
	}
	float changes[] = {command->x, command->y, command->z};
	for (unsigned i = 0; i < 3; ++i) {
		if (!(command->fields & (X << i)))
			continue;
		float saved;
		unsigned cell = 0x3a5 + 4*i;
		__builtin_memcpy(&saved, (const void *)(Q5_MIRROR + cell), sizeof saved);
		Q5_F32(Q5_DERIVED + 0x54 + 4*i) = q5_float_add(changes[i], saved);
		q5_nv_float(cell, Q5_F32(Q5_DERIVED + 0x54 + 4*i));
		q5_settings_store(0);
	}
}

static void correction(const Q5Command *command) {
	int store = (command->fields & P) && command->p == 1;
	if (!(command->fields & S))
		q5_correction_report(GRID);
	else if (command->s >= 1)
		q5_correction_enable(GRID, store);
	else
		q5_correction_disable(GRID, store);
}

static void feature(unsigned mask, int enabled, const char *label) {
	if (enabled)
		EXTRA_FLAGS |= mask;
	else
		EXTRA_FLAGS &= ~mask;
	q5_label_int_line(label, enabled);
}

static void bending(const Q5Command *command) {
	if ((command->fields & (X | Y)) == (X | Y)) {
		float value = q5_probe_result(command->x, command->y);
		q5_report_prefix("Bending at (", command->x, 2);
		q5_report_prefix(",", command->y, 2);
		q5_report_suffix(") = ", value, 2);
	}
}

// 0x12acc. The application handles emergency and other special input
// separately, before this switch.
void q5_dispatch_m(Q5Command *command) {
	uint16_t fields = command->fields;
	switch (command->m) {
	case 3: case 4: case 5: case 26: case 29: case 80: case 117:
	case 350: case 907: case 908: case 909: case 910:
		break;
	case 20: case 21: case 22: case 23: case 24:
	case 25: case 27: case 28: case 30: case 32:
		card_command(command);
		break;
	case 42:
		output_pin(command);
		break;
	case 81:
		if (Q5_U8(Q5_UI + 0x9f) == 1)
			q5_power_off_screen();
		break;
	case 82:
	case 83:
		Q5_U8(0x20002023) = command->m == 83;
		break;
	case 84:
		if (fields & S)
			Q5_U32(0x20000ccc) = 1000u*command->s;
		else {
			q5_wait_motion();
			q5_stop_machine(1);
		}
		break;
	case 85:
		Q5_U32(0x20000cc8) = fields & S ? 1000u*command->s : 0;
		break;
	case 92:
		set_axes(command, Q5_MOTION + 0x2c, 3);
		q5_update_kinematics();
		if (fields & E) {
			Q5_F32(ACTIVE + 0x10) = command->e;
			q5_select_extruder(Q5_U8(ACTIVE));
		}
		break;
	case 99:
		timed_disable(command);
		break;
	case 104: case 109:
		hotend(command, command->m == 109);
		break;
	case 105:
		q5_report_temperature((fields & X) != 0);
		break;
	case 106: case 107:
		fan(command, command->m == 106);
		break;
	case 111:
		debug(command);
		break;
	case 114:
		q5_report_position("M114 ");
		break;
	case 115:
		q5_output("FIRMWARE_NAME:Robin");
		q5_report_print_usage();
		q5_report_printer_mode();
		break;
	case 116:
		wait_heaters();
		break;
	case 119:
		q5_wait_motion();
		q5_sample_endstops();
		q5_sample_endstops();
		q5_report_endstops();
		break;
	case 140:
		bed(command);
		break;
	case 190:
		wait_bed(command);
		break;
	case 200:
		diameter(command);
		break;
	case 201: case 202:
		set_axes(command, Q5_MOTION + (command->m == 201 ? 0x4c : 0x5c), 4);
		q5_update_kinematics();
		break;
	case 203:
		Q5_U8(0x2000ce85) = (fields & S) && command->s != 255;
		break;
	case 204:
		set_pid(command);
		break;
	case 205:
		q5_report_settings();
		break;
	case 206:
		q5_m206_update((uintptr_t)command);
		break;
	case 207:
		set_jerk(command);
		break;
	case 209:
		if (fields & S)
			feature(2, command->s != 0, "Autoretract:");
		break;
	case 220:
		q5_set_speed(fields & S ? command->s : 100);
		break;
	case 221:
		q5_set_flow(fields & S ? command->s : 100);
		break;
	case 226:
		wait_pin(command);
		break;
	case 251:
		adjust_height();
		break;
	case 281:
		q5_info_line("Watchdog feature was not compiled into this version!");
		break;
	case 302:
		if (!(fields & S) || command->s) {
			Q5_U8(Q5_MOTION + 0x10d) |= 128;
			q5_output("Cold extrusion allowed");
		} else {
			Q5_U8(Q5_MOTION + 0x10d) &= 127;
			q5_output("Cold extrusion disallowed");
		}
		break;
	case 303:
		tune_pid(command);
		break;
	case 320: case 321: case 322:
		if (command->m == 322)
			q5_reset_rotation(0);
		else
			q5_set_autolevel(command->m == 320);
		if ((fields & S) && command->s) {
			if (command->m == 321 && command->s == 3)
				q5_reset_rotation(0);
			q5_settings_store(0);
		}
		break;
	case 323:
		correction(command);
		break;
	case 355:
		if (fields & S)
			q5_set_case_light(command->s != 0);
		else
			q5_report_case_light();
		break;
	case 360:
		q5_report_config();
		break;
	case 400:
		q5_wait_motion();
		break;
	case 401:
		q5_save_coordinates();
		break;
	case 402:
		q5_restore_coordinates(!!(fields & X), !!(fields & Y), !!(fields & Z), !!(fields & E),
			fields & F ? command->f : FEED);
		break;
	case 450: case 451: case 452: case 453:
		if (command->m == 451)
			FAN_OVERRIDE = 0;
		q5_report_printer_mode();
		break;
	case 500:
		q5_settings_store(0);
		q5_info_line("Configuration stored to EEPROM.");
		if (Q5_U8(0x20002302) == 1 && Q5_U8(0x2000cb5e) == 1)
			Q5_U8(0x2000cb5e) = 2;
		break;
	case 501:
		q5_settings_load(1);
		q5_select_extruder(Q5_U8(ACTIVE));
		q5_info_line("Configuration loaded from EEPROM.");
		break;
	case 502:
		q5_factory_reset();
		break;
	case 601:
		if ((fields & S) && command->s >= 1)
			q5_suspend_extruders();
		else
			q5_wait_hotends();
		break;
	case 602:
		q5_wait_motion();
		if (fields & S)
			feature(16, command->s >= 1, "Jam debugging:");
		if (command->fields & P)
			feature(32, command->p >= 1, "Jam control disabled:");
		break;
	case 603:
		Q5_U8(0x2000202b) = 1;
		break;
	case 665:
		delta_settings(command);
		break;
	case 890:
		bending(command);
		break;
	case 999:
		if (fields & S)
			q5_fatal_stop("Testing fatal error");
		else
			q5_fatal_report();
		break;
	default:
		if (Q5_DEBUG & 4) {
			q5_print_text("Unknown command:");
			q5_print_command(command);
		}
	}
}
