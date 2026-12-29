// Test-only ARM adapters. The visible caller passes three registers.
// Only the linked selection operation determines the returned result.
#include "boundaries.h"

int panel_select(void *state, const char *path, unsigned mode);
int panel_recover(void *state, const char *path, unsigned mode);

static int select_job(OpenQ5Boundary site, void *state, const char *path, unsigned mode) {
	OpenQ5Selection request = {state, path, mode, -1};
	if (!openq5_resume(site, &request) || request.result == -1)
		__builtin_trap();
	return request.result;
}

int panel_select(void *state, const char *path, unsigned mode) {
	return select_job(OPENQ5_DIALOG_SELECT, state, path, mode);
}

int panel_recover(void *state, const char *path, unsigned mode) {
	return select_job(OPENQ5_DIALOG_RESUME, state, path, mode);
}
