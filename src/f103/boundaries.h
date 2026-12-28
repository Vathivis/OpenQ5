#ifndef OPENQ5_BOUNDARIES_H
#define OPENQ5_BOUNDARIES_H

// A connected emulator test can supply state at each continuation. These
// identifiers describe call sites, not addresses or recovered functions.
typedef enum {
	OPENQ5_CONSTRUCTOR = 1,
	OPENQ5_CONFIG_FILE,
	OPENQ5_PRINT_SETUP,
	OPENQ5_PRINT_POLL,
	OPENQ5_CARD_COMMAND,
	OPENQ5_MAIN_RECORD,
	OPENQ5_DRAIN_RECORD,
	OPENQ5_FATAL_PRINT,
	OPENQ5_INPUT_RETRY,
	OPENQ5_BROWSER_SCAN,
	OPENQ5_BROWSER_NEXT,
	OPENQ5_BROWSER_PREVIOUS,
	OPENQ5_UI_REMOVE,
	OPENQ5_UI_MOUNT,
	OPENQ5_DIALOG_SELECT,
	OPENQ5_DIALOG_RESUME,
	OPENQ5_DIALOG_START
} OpenQ5Boundary;

// Only fields established at the visible command call sites are supplied.
// The path is null for commands without a path. M23 passes mode zero.
typedef struct {
	void *print_state;
	const char *path;
	unsigned mode;
	unsigned command;
} OpenQ5CardCommand;

// On M29 the slot is preserved by the caller for the subsequent echo.
// Only an ordinary record passes it as an argument to the file service.
typedef struct {
	void *print_state;
	const void *slot;
	unsigned end;
} OpenQ5Record;

// The confirmation handlers branch on the file selection return value.
// The service must explicitly supply it before the caller can continue.
typedef struct {
	void *print_state;
	const char *path;
	unsigned mode;
	int result;
} OpenQ5Selection;

int openq5_resume(OpenQ5Boundary site, void *state);

#endif
