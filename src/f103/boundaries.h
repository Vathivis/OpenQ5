#ifndef OPENQ5_BOUNDARIES_H
#define OPENQ5_BOUNDARIES_H

// A connected emulator test can supply state at each continuation. These
// identifiers describe call sites, not addresses or recovered functions.
typedef enum {
	OPENQ5_CONSTRUCTOR = 1,
	OPENQ5_CONFIG_FILE,
	OPENQ5_PRINT_SETUP,
	OPENQ5_PRINT_POLL
} OpenQ5Boundary;

int openq5_resume(OpenQ5Boundary site, void *state);

#endif
