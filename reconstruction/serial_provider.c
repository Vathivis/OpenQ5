// Emulator inputs for the serial card scenario. This fixture implements
// only its agreed replies. It has no storage backend or hardware target.
#include "boundaries.h"
#include "command_queue.h"
#include "sd_print_state.h"

_Static_assert(sizeof(OpenQ5CardCommand) == 16, "card request size");
_Static_assert(sizeof(OpenQ5Record) == 12, "record request size");
_Static_assert(offsetof(OpenQ5Selection, result) == 12, "selection return offset");

#define WRITING Q5_U8((uintptr_t)Q5_PRINT_STATE + 0x46e)

int openq5_resume(OpenQ5Boundary site, void *state) {
	switch (site) {
	case OPENQ5_CONSTRUCTOR:
		return state == 0;
	case OPENQ5_CONFIG_FILE:
		if (state != Q5_PRINT_STATE)
			return 0;
		Q5_U8(Q5_CONFIG + 4) = 3;
		return 1;
	case OPENQ5_PRINT_SETUP:
	case OPENQ5_PRINT_POLL:
		return state == Q5_PRINT_STATE;
	case OPENQ5_CARD_COMMAND: {
		const OpenQ5CardCommand *request = state;
		if (request->print_state != Q5_PRINT_STATE || request->mode)
			return 0;
		if (request->command == 28 && request->path)
			WRITING = 1;
		return 1;
	}
	case OPENQ5_MAIN_RECORD: {
		const OpenQ5Record *request = state;
		const Q5Command *slot = request->slot;
		if (request->print_state != Q5_PRINT_STATE || slot != Q5_COMMAND_QUEUE->slots || !WRITING)
			return 0;
		if (request->end != ((slot->fields & 2) && slot->m == 29))
			return 0;
		if (request->end)
			WRITING = 0;
		return 1;
	}
	default:
		return 0;
	}
}
