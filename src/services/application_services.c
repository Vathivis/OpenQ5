// ARM integration target for the emulator. The unimplemented services
// still stop at their calling sites. Do not use this object on a printer.
#include "card_browser.h"
#include "card_job.h"
#include "settings_reader.h"

int openq5_resume(OpenQ5Boundary site, void *state) {
	if (site == OPENQ5_CONSTRUCTOR)
		return state == 0;
	if (site == OPENQ5_CARD_COMMAND)
		return openq5_card_command(state);
	if (site == OPENQ5_DIALOG_SELECT || site == OPENQ5_DIALOG_RESUME) {
		OpenQ5Selection *request = state;
		if (request->print_state != Q5_PRINT_STATE || request->mode)
			return 0;
		request->result = openq5_select_job(request->print_state, request->path);
		return 1;
	}
	if (state != Q5_PRINT_STATE)
		return 0;
	switch (site) {
	case OPENQ5_CONFIG_FILE:
		return openq5_read_settings(1);
	case OPENQ5_PRINT_SETUP:
		return openq5_register_card(state);
	case OPENQ5_PRINT_POLL:
		return openq5_job_poll(state);
	case OPENQ5_DIALOG_START:
		return openq5_start_job(state);
	case OPENQ5_BROWSER_SCAN:
	case OPENQ5_BROWSER_NEXT:
	case OPENQ5_BROWSER_PREVIOUS:
		openq5_browse(site == OPENQ5_BROWSER_PREVIOUS);
		return 1;
	default:
		return 0;
	}
}
