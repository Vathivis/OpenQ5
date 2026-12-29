#include "display_actions.h"
#include "boundaries.h"
#include "sd_print_state.h"
#include "display_actions_io.h"
#include "display_dialog.h"
#include "display_request_blocks.h"
#include "config.h"
#include "sd_name_io.h"
#include "sd_remove.h"
#include "serial.h"
#include "services.h"
#include "travel.h"
#ifdef OPENQ5_FILE_PANEL
#include "inspection_panel.h"
#endif
#ifdef OPENQ5_SIMULATED_PANEL
#include "simulated_stop.h"
#endif
#ifdef OPENQ5_GUARD_SELECTION
#include "command_queue.h"
#endif
#ifdef OPENQ5_PANEL_GUARDS
#include "card_job.h"
#include "display_navigation.h"
#include "display_print.h"
#include "report.h"
#endif

enum {
	ACTIONS = 0x2000cc90, HEAD = ACTIONS + 40, TAIL = ACTIONS + 41,
	QUEUE = 0x2000ba5c, COMMANDS = 0x20001974, MIRROR = 0x20009a28
};

static void enqueue(uintptr_t address, const char *line) {
	Q5Serial *serial = (Q5Serial *)address;
	while (*line)
		q5_enqueue_text(serial->queue, *line++);
}

void q5_queue_home_and_zero(uintptr_t queue) {
	enqueue(queue, "G28\nG1 Z0\n");
}

void q5_queue_home(uintptr_t queue) {
	enqueue(queue, "G28\n");
}

void q5_menu_enqueue(int action) {
	unsigned tail = Q5_U8(TAIL);
	unsigned next = tail == 19 ? 0 : tail + 1;
	if (next == Q5_U8(HEAD))
		Q5_U8(HEAD) = next == 19 ? 0 : next + 1;
	Q5_U16(ACTIONS + 2 * tail) = action;
	Q5_U8(TAIL) = next;
}

void q5_menu_request_restart(void) {
	q5_buffer_write(5, 0, 0);
	Q5_U8(0x2000cce8) = 1;
}

static void close_dialog(void) {
	q5_text_background(Q5_U32(Q5_UI + 4));
	if (q5_window_valid(Q5_HANDLE(Q5_DIALOG_WINDOW)))
		q5_window_delete(Q5_HANDLE(Q5_DIALOG_WINDOW));
}

static void restore_target(unsigned type) {
	if (!Q5_U8(0x20009a24) && (type == 7 || type == 8 || type == 11 || type == 14))
		Q5_U32(Q5_U32(0x20001748) + 60) = Q5_U32(Q5_UI + 0x68);
}

static void cancel(void) {
	unsigned type = Q5_U8(Q5_DIALOG);
	if (type == 15) {
		q5_menu_01();
		return;
	}
	if (type == 19)
		Q5_U8(0x20002302) = 0;
	q5_menu_back();
	type = Q5_U8(Q5_DIALOG);
	restore_target(type);
	if (type == 2) {
#ifndef OPENQ5_PROTECT_RECOVERY_MEDIA
		q5_fat_unlink((const char *)0x20001ce0);
#endif
		Q5_U8(Q5_UI + 0x1d8) = 0;
		uint8_t marker = 0xa9;
		q5_nv_write(0x44c, &marker, 1);
		Q5_U8(MIRROR + 0x44c) = marker;
	}
}

static void stop_print(void) {
	if (!Q5_U8(Q5_DIALOG + 1))
		Q5_U8(Q5_DIALOG + 1) = 1;
#ifdef OPENQ5_PANEL_GUARDS
	if (!openq5_remove_recovery())
		q5_error_line("SD recovery cleanup failed");
#else
	q5_fat_unlink((const char *)0x20001ce0);
#endif
	Q5_U32(Q5_UI + 0x1dc) = 0;
	Q5_U8(Q5_UI + 0x1d8) = 0;
	q5_menu_enqueue(0x454);
	if (Q5_U8(Q5_UI + 0xfb) == 1) {
		Q5_U8(Q5_UI + 0xfb) = 0;
		Q5_U16(Q5_UI + 0xfc) = 0;
		Q5_U8(Q5_UI + 0xf4) = 0;
	}
	q5_menu_01();
}

static void reset_settings(void) {
	q5_dialog_screen(16);
	q5_gui_pump();
	if (Q5_U32(0x20001cd4) << 1) {
		uint32_t zero = 0, readback;
		Q5_U32(0x20001cd4) = 0;
		q5_nv_write(0x7c5, &zero, 4);
		for (unsigned i = 0; i < 4; ++i)
			Q5_U8(MIRROR + 0x7c5 + i) = 0;
		q5_nv_read(0x7c5, &readback, 4);
	}
	q5_factory_reset();
	q5_settings_store(0);
	close_dialog();
	q5_menu_01();
}

// 0x25a40 and 0x25a68. The caller uses the selection result in different
// ways on the start and recovery pages. Keep the dialog pending if no
// service response is available.
static int confirm_file(unsigned type) {
	OpenQ5Selection request = {Q5_PRINT_STATE, (const char *)0x20002268, 0, 0};
	OpenQ5Boundary select = type == 1 ? OPENQ5_DIALOG_SELECT : OPENQ5_DIALOG_RESUME;
	if (!openq5_resume(select, &request))
		return type;
	if (type == 2) {
		display_resume_ready(request.result);
	} else if (request.result) {
		display_start_ready(request.result);
		if (!openq5_resume(OPENQ5_DIALOG_START, Q5_PRINT_STATE))
			return type;
#ifdef OPENQ5_PROTECT_RECOVERY_MEDIA
		if (!Q5_PRINT_STATE->active) {
			q5_menu_clear();
			q5_menu_01();
		}
#endif
#ifdef OPENQ5_PANEL_GUARDS
	} else {
		// Selection failed after the confirmation started the timer.
		q5_print_time_stop();
		q5_menu_clear();
		q5_menu_01();
#endif
	}
	return 0;
}

int q5_dialog_event(Q5Message *message) {
#ifdef OPENQ5_SIMULATED_PANEL
	if (openq5_stopped())
		return 0;
#endif
#ifdef OPENQ5_FILE_PANEL
	if (message->id == 0x26 && Q5_U8(Q5_DIALOG) == 1 &&
			message->source == Q5_HANDLE(Q5_CONFIRM) && !openq5_panel_confirm(message->data))
		return 0;
#endif
	if (message->id != 0x26 || message->data != 2)
		return 0;
	if (message->source != Q5_HANDLE(Q5_CONFIRM)) {
		if (message->source == Q5_HANDLE(Q5_CANCEL)) {
#ifdef OPENQ5_GUARD_SELECTION
			if (Q5_U8(Q5_DIALOG) == 1 && !openq5_clear_selection(Q5_PRINT_STATE)) {
				q5_error_line("SD request failed");
				return 0;
			}
#endif
#ifdef OPENQ5_PROTECT_RECOVERY_MEDIA
			// Keep the window and marker available for a remount and
			// retry when the record could not be removed from the card.
			if (Q5_U8(Q5_DIALOG) == 2 && !openq5_remove_recovery()) {
				q5_error_line("SD recovery cleanup failed");
				return 0;
			}
#endif
			close_dialog();
			cancel();
		}
		return 0;
	}
#ifdef OPENQ5_PANEL_GUARDS
	// A serial job can start while a selection dialog is already open.
	// Leave Cancel available without resetting the running job's clock.
	if (Q5_U8(Q5_DIALOG) == 1 && openq5_job_busy(Q5_PRINT_STATE))
		return 0;
#endif
#ifdef OPENQ5_GUARD_SELECTION
	if (Q5_U8(Q5_DIALOG) == 1) {
		// The receiver runs before touch release. Do not select, save
		// a name or start a file before dispatching a pending M22.
		const Q5Command *next = q5_peek_command();
		if (Q5_COMMAND_QUEUE->fatal || (next && !next->from_script &&
				(next->fields & 2) && (next->m == 22 || next->m == 81 || next->m == 112)))
			return 0;
	}
#endif
	close_dialog();
	unsigned type = Q5_U8(Q5_DIALOG);
	switch (type) {
	case 0:
		stop_print();
		return 0;
	case 1:
		Q5_U8(0x2000ce81) = 0;
		Q5_U32(Q5_UI + 0x40) = 0;
		Q5_U32(Q5_UI + 0x44) = 0;
		Q5_U32(Q5_UI + 0x48) = 0;
		if (Q5_U8(Q5_UI + 0x1d8) == 1) {
			Q5_U32(Q5_UI + 0x1dc) = Q5_U32(0x20001ff8);
			Q5_U16(0x200028aa) = 0;
		}
		q5_print_time_reset();
		q5_print_time_start();
		q5_menu_03();
		Q5_U32(Q5_UI + 0x1e8) = 100;
		Q5_U32(Q5_UI + 0x1e4) = 100;
		q5_set_flow(Q5_I32(Q5_UI + 0x1e8));
		q5_set_speed(Q5_I32(Q5_UI + 0x1e4));
		return confirm_file(type);
	case 2:
		return confirm_file(type);
	case 6:
		q5_menu_request_restart();
		break;
	case 8:
		Q5_U8(Q5_DIALOG + 2) = 1;
		return 0;
	case 12:
		Q5_U8(Q5_DIALOG + 3) = 1;
		return 0;
	case 15:
		reset_settings();
		return 0;
	case 17:
		for (unsigned i = 0; i < 201; ++i)
			Q5_U8(COMMANDS + i) = 0;
		q5_spi_read((void *)COMMANDS, 0xeb4, 201);
		Q5_U32(0x200028a0) = COMMANDS;
		close_dialog();
		break;
	case 18:
		q5_queue_home_and_zero(QUEUE);
		close_dialog();
		break;
	case 19:
		close_dialog();
		break;
	default:
		restore_target(type);
		break;
	}
	q5_menu_back();
	return 0;
}
