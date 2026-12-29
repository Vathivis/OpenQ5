#include "sd_main_loop.h"
#ifdef OPENQ5_STOP_GUARD
#include "simulated_stop.h"
#include "thermal_control.h"
#endif
#include "boundaries.h"
#include "command.h"
#include "display_menu.h"
#include "display_navigation.h"
#include "display_pointer.h"
#include "display_print.h"
#include "display_print_page.h"
#include "format.h"
#include "interrupts.h"
#include "numbers.h"
#include "runtime.h"
#include "sd_loop_queue.h"
#include "sd_open.h"
#include "sd_print_inputs.h"
#include "sd_print_state.h"
#include "sd_receiver_io.h"
#include "sd_reopen_io.h"
#include "sd_resume_file.h"
#include "sd_stream.h"
#include "single_runtime.h"
#include "thermal_periodic.h"
#include "transfer_poll.h"
#ifdef OPENQ5_INSPECT_JOB
#include "card_job.h"
#include "command_queue.h"
#endif

enum {
	PAUSE_REQUEST = 0x20001cd8, SAVED_Z = 0x20001cdc, PRINT_TIME = 0x2000c828,
	RECORD_LENGTH = 100
};

static void display_status(void) {
	if (Q5_U8(Q5_UI + 0xf4) != 1)
		return;
#ifndef OPENQ5_INSPECTION_PANEL
	if (Q5_U8(Q5_MENU_ID) != 1)
		return;
#endif
#ifdef OPENQ5_INSPECT_JOB
	if (!Q5_COMMAND_QUEUE->fatal)
		openq5_finish_inspection(1);
#ifdef OPENQ5_INSPECTION_PANEL
	// Stop the reader on every page. Only Home owns the warning field.
	if (Q5_U8(Q5_MENU_ID) != 1)
		return;
#endif
#endif
	Q5_PRINT_STATE->active = 0;
	q5_text_background(Q5_U32(Q5_UI + 4));
	q5_text_foreground(255);
	for (int i = 0; i < 6; ++i) {
		if (Q5_U8(Q5_UI + 0xf5 + i) == 1) {
#if defined(OPENQ5_COLD_START) || defined(OPENQ5_SIMULATED_BOARD)
			// These tests have one tool and one bed. Both sensors can
			// set the common high temperature flag in check_range.
			// Rewrite all 12 cells when a shorter warning replaces a longer one.
			static const uint8_t faults[][13] = {
				"TOOL LOW    ", "TEMP HIGH   ", "TOOL NO RISE",
				"BED LOW     ", "BED HIGH    ", "BED NO RISE ",
			};
			q5_draw_text_at(faults[i], 232, 210);
#else
			q5_draw_text_at((const uint8_t *)Q5_RESOURCE(0x71628 + i*12), 232, 210);
#endif
			break;
		}
	}
	q5_text_background(Q5_U32(Q5_UI + 4));
	q5_text_foreground(Q5_U32(Q5_UI + 8));
}

// 0x10354. The first call beyond the application at 0x10478 is unconditional.
static void before_scan(void) {
	q5_watchdog_reload();
	display_status();
	q5_poll_print_inputs();
	q5_queue_level_point(Q5_CONSOLE);
	if (Q5_U8(0x2000cba4) == 1) {
		Q5_U8(0x2000cba4) = 0;
		q5_menu_clear();
		q5_menu_03();
	}
	if (Q5_U8(PAUSE_REQUEST) == 1) {
		Q5_U8(PAUSE_REQUEST) = 0;
		q5_print_time_stop();
		Q5_U8(0x200027e8) |= 1;
		q5_menu_clear();
		q5_menu_06();
	}
}

static void save_recovery(void) {
#ifdef OPENQ5_INSPECT_JOB
	return;
#endif
#ifdef OPENQ5_PROTECT_RECOVERY_MEDIA
	if (!Q5_RESUME_RECORD->path[0])
		return;
#endif
	float z = Q5_CURRENT(2);
	if (q5_float_equal(Q5_F32(SAVED_Z), z) || Q5_PRINT_STATUS != 1)
		return;
	// Even a failed open consumes this change in Z.
	Q5_F32(SAVED_Z) = z;
	// Reserve room for five fixed-point float fields. Only the first
	// 100 bytes, including any zero padding, belong to the file.
	uint8_t record[320];
	q5_clear_bytes(record, RECORD_LENGTH);
	int tool = Q5_U8(Q5_U32(0x20001748));
	double feed = q5_float_to_double(Q5_F32(0x200020c4));
	double height = q5_float_to_double(Q5_CURRENT(2));
	int minutes = Q5_U8(PRINT_TIME + 2), hours = Q5_U16(PRINT_TIME);
	int fan = Q5_U8(0x2000202a);
	double bed = q5_float_to_double(Q5_F32(Q5_BED + 12));
	double t0 = q5_float_to_double(Q5_F32(Q5_U32(Q5_HEATERS) + 12));
	int32_t position = (int32_t)Q5_PRINT_STATE->position;
	if (Q5_U8(Q5_CONFIG + 0x74) == 1) {
		q5_format(record, (const uint8_t *)"P:%d|T0:%.2f|B:%.2f|FanSp:%d|h:%d|m:%d|Z:%.2f|F:%.2f|C:%d|",
			position, t0, bed, fan, hours, minutes, height, feed, tool);
	} else {
		double t1 = q5_float_to_double(Q5_F32(Q5_U32(Q5_HEATERS + 4) + 12));
		q5_format(record, (const uint8_t *)"P:%d|T0:%.2f|T1:%.2f|B:%.2f|FanSp:%d|h:%d|m:%d|Z:%.2f|F:%.2f|C:%d|",
			position, t0, t1, bed, fan, hours, minutes, height, feed, tool);
	}
	if (!q5_file_open(Q5_RESUME_FILE, Q5_RESUME_PATH, Q5_OPEN_ALWAYS | Q5_FILE_WRITE)) {
		uint32_t done;
		q5_file_write(Q5_RESUME_FILE, record, RECORD_LENGTH, &done);
		q5_file_close(Q5_RESUME_FILE);
	}
}

// These local comparisons start with independent application state. The
// result identifies the next boundary. No external service is supplied.
enum Boundary { SCAN, RECORD, END_FILE };

static enum Boundary next_pass(void) {
#ifdef OPENQ5_STOP_GUARD
	if (openq5_stopped()) {
		openq5_finish_stop();
		return SCAN;
	}
#endif
	q5_idle_service();
	q5_transfer_poll();
	before_scan();
	return SCAN;
}

static enum Boundary loop_after_record(Q5Command *command);

// 0x1047c
static enum Boundary scan_pass(int connected) {
#ifdef OPENQ5_STOP_GUARD
	if (openq5_stopped()) {
		openq5_finish_stop();
		q5_watchdog_reload();
		if (Q5_U8(0x2000ce86)) {
			Q5_U8(0x2000ce86) = 0;
			q5_manage_heaters();
		}
		q5_receive_commands();
		Q5Command *command = q5_peek_command();
		if (command) {
			q5_dispatch_command(command);
			q5_finish_command(command);
		}
		return SCAN;
	}
#endif
	q5_g333_service(Q5_CONSOLE);
	q5_queue_script(Q5_CONSOLE);
	save_recovery();
	if (Q5_U8(Q5_MOTION + 0x10e) & 1) {
		q5_report_busy(2);
	} else {
		q5_receive_commands();
		q5_touch_map();
		q5_gui_pump();
		q5_poll_ui_event(Q5_UI_FROM_MAIN);
		Q5Command *command = q5_peek_command();
		if (command) {
			if (q5_recording_line(command->from_script)) {
				// 0x10602 (M29) or 0x105fa (other commands).
				unsigned end = (command->fields & 2) && command->m == 29;
				OpenQ5Record request = {Q5_PRINT_STATE, command, end};
				if (!connected || !openq5_resume(OPENQ5_MAIN_RECORD, &request))
					return end ? END_FILE : RECORD;
				return loop_after_record(command);
			}
			q5_dispatch_command(command);
			q5_finish_command(command);
		}
	}
	return next_pass();
}

__attribute__((used)) static enum Boundary loop_after_scan(void) {
	return scan_pass(0);
}

// 0x10606. Both recording paths share this application tail.
__attribute__((used)) static enum Boundary loop_after_record(Q5Command *command) {
	q5_echo_command(command);
	q5_finish_command(command);
	return next_pass();
}

void q5_main_loop(void) {
	before_scan();
	while (openq5_resume(OPENQ5_PRINT_POLL, Q5_PRINT_STATE)) {
		if (scan_pass(1) != SCAN)
			return;
	}
}
