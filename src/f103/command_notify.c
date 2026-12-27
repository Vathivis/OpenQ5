#include "command.h"

// 0x0f04e is a single return. This only describes the immediate callback.
// The queued M112 still reaches the command dispatcher.
void q5_m112_callback(void) {
}

// 0x14b60 is a separate branch to the same callback.
void q5_m112_notify(void) {
	q5_m112_callback();
}
