#ifndef OPENQ5_INSPECTION_RESOURCES_H
#define OPENQ5_INSPECTION_RESOURCES_H

#include "home_panel.h"

// These strings and image keys belong to the cold inspection emulator.
// Resource numbers identify the caller. Never read a vendor flash address.
static inline void openq5_inspection_labels(void) {
	Q5_U32(0x2000ad54) = (uintptr_t)"FILES";
	Q5_U32(0x2000ad58) = (uintptr_t)"PREVIOUS";
	Q5_U32(0x2000ad5c) = (uintptr_t)"NEXT";
	Q5_U32(0x2000aaac) = (uintptr_t)"BACK";
	Q5_U32(0x2000ad64) = (uintptr_t)"READING";
	Q5_U32(0x2000ad68) = (uintptr_t)"EMPTY DIRECTORY";
	Q5_U32(0x2000ad6c) = (uintptr_t)"NO FILES";
	Q5_U32(0x2000aab0) = (uintptr_t)"CONFIRM";
	Q5_U32(0x2000ad40) = (uintptr_t)"READ FILE FOR COLD TEST?";
	Q5_U32(0x2000ad38) = (uintptr_t)"OK";
	Q5_U32(0x2000ad3c) = (uintptr_t)"CANCEL";
	Q5_U32(0x2000aabc) = (uintptr_t)"COLD TEST";
	Q5_U32(0x2000ae04) = (uintptr_t)"OPTIONS";
}

static inline const uint8_t *openq5_inspection_image(uintptr_t token) {
	switch (token) {
	case Q5_RESOURCE(0x47f74): return (const uint8_t *)"previous";
	case Q5_RESOURCE(0x47f84): return (const uint8_t *)"next";
	case Q5_RESOURCE(0x47f98): return (const uint8_t *)"back";
	case Q5_RESOURCE(0x47fa8): return (const uint8_t *)"folder";
	case Q5_RESOURCE(0x47fb4): return (const uint8_t *)"file";
	case Q5_RESOURCE(0x2ea3c): return (const uint8_t *)"options";
	case Q5_RESOURCE(0x2ea4c): return (const uint8_t *)"nozzle";
	case Q5_RESOURCE(0x2ea64): return (const uint8_t *)"plate";
	case Q5_RESOURCE(0x2ea7c):
	case Q5_RESOURCE(0x2eab8): return (const uint8_t *)"blower";
	case Q5_RESOURCE(0x2eacc): return (const uint8_t *)"done";
	default: return openq5_image_name(token);
	}
}

static inline const uint8_t *openq5_inspection_text(unsigned offset) {
	switch (offset) {
	case 0x26114:
	case 0x2e5f0: return (const uint8_t *)"";
	case 0x2ea94: return (const uint8_t *)"%d%d:%d%d:%d%d %.1f";
	case 0x2eab0: return (const uint8_t *)"%d/%d";
	case 0x2e86c:
	case 0x2e9e4: return (const uint8_t *)"%u";
	case 0x2e0d0: return (const uint8_t *)"INSPECTION";
	default: __builtin_trap();
	}
}

#endif
