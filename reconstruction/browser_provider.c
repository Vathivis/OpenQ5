// Test the scanner and the two selection calls in isolation. Keep pause,
// recording and recovery inputs separate from this provider.
#include "boundaries.h"
#include "card_browser.h"
#include "sd_open.h"
#include "sd_print_state.h"

// Normal selection and start are separate requests. An accepted selection
// has a real file handle. Its FAT success code is zero, unlike the dialog.
static int select_job(OpenQ5Selection *request) {
	Q5PrintState *job = request->print_state;
	if (job != Q5_PRINT_STATE || request->mode || !request->path)
		return 0;
	request->result = 0;
	if (!job->file.volume && !q5_file_open(&job->file, request->path, Q5_FILE_READ)) {
		job->size = job->file.size;
		job->position = 0;
		request->result = 1;
	}
	return 1;
}

int openq5_resume(OpenQ5Boundary site, void *state) {
	if (site == OPENQ5_CONSTRUCTOR)
		return state == 0;
	if (site == OPENQ5_DIALOG_SELECT)
		return select_job(state);
	if (state != Q5_PRINT_STATE)
		return 0;
	switch (site) {
	case OPENQ5_CONFIG_FILE:
		Q5_U8(Q5_CONFIG + 4) = 3;
		return 1;
	case OPENQ5_PRINT_SETUP:
		return q5_volume_register(1, &Q5_PRINT_STATE->volume) == 0;
	case OPENQ5_PRINT_POLL:
		return 1;
	case OPENQ5_DIALOG_START:
		if (!Q5_PRINT_STATE->file.volume)
			return 0;
		// The only known history initializer is in the recovery path.
		// Give normal commands the same 20-slot history before activation.
		Q5_U32((uintptr_t)state + 0x940) = (uintptr_t)state + 0x8f0;
		Q5_PRINT_STATE->active = 1;
		return 1;
	case OPENQ5_BROWSER_SCAN:
	case OPENQ5_BROWSER_NEXT:
	case OPENQ5_BROWSER_PREVIOUS:
		openq5_browse(site == OPENQ5_BROWSER_PREVIOUS);
		return 1;
	default:
		return 0;
	}
}
