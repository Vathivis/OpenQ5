#ifndef OPENQ5_DISPLAY_ACTION_TIME_H
#define OPENQ5_DISPLAY_ACTION_TIME_H

#include "interrupts.h"
#include "registers.h"

// The two branches at 0x4fc86 and 0x4fc92 join this common tail at 0x5120a.
__attribute__((used, retain)) static void display_action_time(void) {
	Q5_U32(0x200027ec) = q5_millis() + 30000;
}

#endif
