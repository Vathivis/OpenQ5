#ifndef OPENQ5_SD_BROWSER_H
#define OPENQ5_SD_BROWSER_H

#include "display_menu.h"
#include "sd_print_state.h"

enum {
	Q5_BROWSER = 0x2000212c,
	Q5_BROWSER_LEVELS = Q5_BROWSER + 0x78,
	Q5_BROWSER_DEPTH = Q5_BROWSER + 0xf0,
	Q5_BROWSER_WINDOW = Q5_BROWSER + 0xf2,
	Q5_BROWSER_CURSOR = Q5_PRINT_ADDRESS + offsetof(Q5PrintState, browser_cursor),
	Q5_BROWSER_COUNT = Q5_PRINT_ADDRESS + offsetof(Q5PrintState, browser_count),
	Q5_BROWSER_PATH = Q5_PRINT_ADDRESS + offsetof(Q5PrintState, path)
};

void q5_menu_02(void);

#endif
