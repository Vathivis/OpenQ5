#ifndef OPENQ5_HOME_PANEL_H
#define OPENQ5_HOME_PANEL_H

#include "display_menu.h"

// The independent emulator builds use these English labels and image names.
// The application owns the strings. Pixel data comes through the SPI driver.
static inline void openq5_home_labels(void) {
	const uintptr_t home = 0x2000ab24;
	Q5_U32(home) = (uintptr_t)"HOME";
	Q5_U32(home + 4) = (uintptr_t)"HEAT";
	Q5_U32(home + 16) = (uintptr_t)"FILES";
	Q5_U32(home + 32) = (uintptr_t)"SETTINGS";
	Q5_U32(home + 36) = (uintptr_t)"TOOLS";
#ifdef OPENQ5_SIMULATED_BOARD
	Q5_U32(home + 44) = (uintptr_t)"OPENQ5 - SIMULATOR";
	Q5_U32(home + 48) = (uintptr_t)"OPENQ5 - SIMULATOR";
#else
	Q5_U32(home + 44) = (uintptr_t)"OPENQ5 - COLD TEST";
	Q5_U32(home + 48) = (uintptr_t)"OPENQ5 - COLD TEST";
#endif
}

static inline const uint8_t *openq5_image_name(uintptr_t token) {
	switch (token) {
	case Q5_RESOURCE(0x258e4): return (const uint8_t *)"tool";
	case Q5_RESOURCE(0x25904): return (const uint8_t *)"bed";
	case Q5_RESOURCE(0x2588c): return (const uint8_t *)"fan";
	case Q5_RESOURCE(0x258c0): return (const uint8_t *)"turn";
	case Q5_RESOURCE(0x25950): return (const uint8_t *)"heat";
	case Q5_RESOURCE(0x25920): return (const uint8_t *)"tools";
	case Q5_RESOURCE(0x25930): return (const uint8_t *)"settings";
	case Q5_RESOURCE(0x2593c): return (const uint8_t *)"files";
	default: __builtin_trap();
	}
}

uintptr_t openq5_home_font(void);

#endif
