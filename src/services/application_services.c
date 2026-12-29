// ARM integration target for the emulator. These service choices have
// no verified stock bodies. Do not use this object on a printer.
#include "card_browser.h"
#include "card_job.h"
#include "card_record.h"
#include "report.h"
#include "settings_reader.h"
#ifdef OPENQ5_STOP_GUARD
#include "simulated_stop.h"
#endif
#if defined(OPENQ5_COLD_START) || defined(OPENQ5_SIMULATED_BOARD)
#include "command_queue.h"
#include "sd_browser_page.h"
#include "sd_fat.h"
#endif

int openq5_resume(OpenQ5Boundary site, void *state) {
	if (site == OPENQ5_CONSTRUCTOR) {
		if (state)
			return 0;
#ifdef OPENQ5_STOP_GUARD
		openq5_stop_init();
#endif
#if defined(OPENQ5_COLD_START) || defined(OPENQ5_STOP_GUARD)
		// OpenQ5 owns these initial values. Register the empty FAT
		// object in RAM without probing the card before clock setup.
		// Each fresh or reopened job still resets its own cursor.
		Q5_PRINT_STATE->next_position = (uintptr_t)Q5_PRINT_STATE->history;
		return openq5_register_card(Q5_PRINT_STATE);
#else
		return 1;
#endif
	}
	if (site == OPENQ5_CARD_COMMAND)
#ifdef OPENQ5_REJECT_UPLOADS
		return openq5_card_command(state, 1);
#else
		return openq5_card_command(state, 0);
#endif
	if (site == OPENQ5_MAIN_RECORD || site == OPENQ5_DRAIN_RECORD)
		return openq5_record_command(state);
	if (site == OPENQ5_DIALOG_SELECT || site == OPENQ5_DIALOG_RESUME) {
		OpenQ5Selection *request = state;
		if (request->print_state != Q5_PRINT_STATE || request->mode)
			return 0;
		request->result = openq5_select_job(request->print_state, request->path);
		return 1;
	}
	if (state != Q5_PRINT_STATE)
		return 0;
	int ok;
	switch (site) {
	case OPENQ5_CONFIG_FILE: {
		unsigned options = OPENQ5_SCALARS;
#ifndef OPENQ5_IMMEDIATE_SETTINGS
		options |= OPENQ5_STAGE_WRITES;
#endif
#ifndef OPENQ5_SCALAR_SETTINGS
		options |= OPENQ5_DISPLAY_FIELDS;
#endif
#ifdef OPENQ5_CHECK_SENSORS
		options |= OPENQ5_SENSOR_CHECK;
#endif
#ifdef OPENQ5_REJECT_DIAGNOSTICS
		options |= OPENQ5_NO_AUTO_TEST;
#endif
		OpenQ5SettingsStatus status = openq5_read_settings(options);
		if (status != OPENQ5_SETTINGS_OK)
			openq5_settings_fault(status);
		return 1;
	}
	case OPENQ5_PRINT_SETUP:
#if defined(OPENQ5_COLD_START) || defined(OPENQ5_SIMULATED_BOARD)
		// The profile reader has closed its file. The cached root can
		// now describe a different card, even with no handles open.
		if (!openq5_mount_card(state)) {
#ifdef OPENQ5_SIMULATED_BOARD
			openq5_request_stop();
#endif
			q5_volume_register(1, 0);
			Q5_PRINT_STATE->mounted = 0;
			Q5_PRINT_STATE->scan_status = OPENQ5_DIRECTORY_ERROR;
			Q5_U8(Q5_BROWSER + 0x13c) = 0;
#ifdef OPENQ5_SIMULATED_BOARD
			// The stop latch blocks new work. The original fatal
			// message would also block reports and recommend M999.
			q5_error_line("SD startup mount failed");
#else
			Q5_COMMAND_QUEUE->fatal = "SD startup mount failed";
			q5_error_line(Q5_COMMAND_QUEUE->fatal);
#endif
		}
		// Keep the timer and status loop running after a media failure.
		return 1;
#else
		ok = openq5_prepare_card(state);
		break;
#endif
	case OPENQ5_UI_MOUNT:
		ok = openq5_mount_card(state);
		break;
	case OPENQ5_UI_REMOVE:
		ok = openq5_release_card(state);
		break;
	case OPENQ5_PRINT_POLL:
	case OPENQ5_INPUT_RETRY:
		ok = openq5_job_poll(state);
		break;
	case OPENQ5_FATAL_PRINT:
		ok = openq5_abort_print(state);
		break;
	case OPENQ5_DIALOG_START:
		ok = openq5_start_job(state);
		break;
	case OPENQ5_BROWSER_SCAN:
	case OPENQ5_BROWSER_NEXT:
	case OPENQ5_BROWSER_PREVIOUS:
		openq5_browse(site == OPENQ5_BROWSER_PREVIOUS);
		return 1;
	default:
		return 0;
	}
	// A handled I/O failure still returns to the caller. In particular,
	// timer setup and the fatal handler must run even if a card is absent.
	if (!ok)
		q5_error_line("SD request failed");
	return 1;
}
