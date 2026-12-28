// Invoke only the known parser tail. The comparison supplies framing
// through the same file reader as the full service tests.
#include "boundaries.h"
#include "sd_print_state.h"
#include "settings_reader.h"

int openq5_resume(OpenQ5Boundary site, void *state) {
	// These three acknowledgements allow the reset test to reach the
	// serial loop. The other services are outside this fixture.
	if (site == OPENQ5_CONSTRUCTOR)
		return state == 0;
	if (state != Q5_PRINT_STATE)
		return 0;
	if (site != OPENQ5_CONFIG_FILE)
		return site == OPENQ5_PRINT_SETUP || site == OPENQ5_PRINT_POLL;
	return openq5_read_settings(0) == OPENQ5_SETTINGS_OK;
}
