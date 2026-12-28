#include "sd_config_defaults.h"
#include "display_menu.h"
#include "numbers.h"
#include "nv.h"
#include "settings.h"
#include "state.h"

enum {
	PROBE_CELL = 0x7fc, PROBE_VALUE = 0x54455354,
	VERSION_CELL = 0x5dc, VERSION = 0x76323033
};

enum Format {
	WORD, BYTE, BYTE_IN_WORD,
	STORE_INTEGER, // Convert a float on store. Restore the raw word.
	FLOAT_INTEGER  // Convert in both directions.
};

typedef struct {
	uintptr_t live;
	uint16_t cell;
	uint8_t format, count;
} Setting;

// Entries follow EEPROM transaction order. Byte settings also have
// four-byte spacing in the mirror. Some words start at odd addresses.
static const Setting settings[] = {
	// Display colors, limits and menu options.
	{Q5_UI + 0x004, 0x5e0, WORD, 4},
	{Q5_UI + 0x018, 0x5f0, WORD, 1},
	{Q5_UI + 0x014, 0x5f4, WORD, 1},
	{Q5_UI + 0x01c, 0x5f8, WORD, 2},
	{Q5_UI + 0x092, 0x600, BYTE_IN_WORD, 1},
	{Q5_UI + 0x093, 0x604, BYTE, 1},
	{Q5_UI + 0x084, 0x608, BYTE, 1},
	{Q5_UI + 0x288, 0x60c, STORE_INTEGER, 2},
	{Q5_UI + 0x09f, 0x614, BYTE, 1},
	{Q5_UI + 0x09a, 0x618, BYTE, 4},
	{Q5_UI + 0x0a8, 0x628, WORD, 1},
	{Q5_UI + 0x0a0, 0x62c, WORD, 1},
	{Q5_UI + 0x0b0, 0x630, WORD, 1},
	{Q5_UI + 0x0ac, 0x798, WORD, 1},
	{Q5_UI + 0x0a4, 0x79c, WORD, 1},
	{Q5_UI + 0x0b4, 0x7a0, WORD, 1},
	{Q5_UI + 0x0c1, 0x634, BYTE, 2},
	{Q5_UI + 0x0c4, 0x63c, WORD, 12},
	{Q5_UI + 0x20c, 0x400, WORD, 1},

	// Geometry and axis settings. This part of the live block is Q5_CONFIG.
	{Q5_UI + 0x220, 0x66c, BYTE, 4},
	{Q5_UI + 0x2c8, 0x39d, WORD, 1},
	{Q5_UI + 0x2cc, 0x67c, WORD, 1},
	{Q5_UI + 0x2d0, 0x371, WORD, 1},
	{Q5_UI + 0x2d4, 0x680, WORD, 1},
	{Q5_UI + 0x2d8, 0x684, BYTE, 2},
	{Q5_UI + 0x2dc, 0x328, WORD, 1},
	{Q5_UI + 0x2e0, 0x330, WORD, 6},
	{Q5_UI + 0x228, 0x003, WORD, 3},
	{Q5_UI + 0x234, 0x0c8, WORD, 1},
	{Q5_UI + 0x238, 0x12c, WORD, 1},
	{Q5_UI + 0x23c, 0x00f, WORD, 3},
	{Q5_UI + 0x248, 0x0cc, WORD, 1},
	{Q5_UI + 0x24c, 0x130, WORD, 1},
	{Q5_UI + 0x250, 0x033, WORD, 3},
	{Q5_UI + 0x25c, 0x0d4, WORD, 1},
	{Q5_UI + 0x260, 0x138, WORD, 1},
	{Q5_UI + 0x264, 0x03f, WORD, 3},
	{Q5_UI + 0x270, 0x01b, WORD, 3},
	{Q5_UI + 0x27c, 0x68c, WORD, 3},

	// Tool count, directions, inputs, limits and offsets.
	{Q5_UI + 0x290, 0x698, BYTE, 11},
	{Q5_UI + 0x315, 0x6c4, BYTE, 5},
	{Q5_UI + 0x29c, 0x091, WORD, 3},
	{Q5_UI + 0x2a8, 0x6d8, WORD, 3},
	{Q5_UI + 0x2b4, 0x6e4, BYTE, 18},
	{Q5_UI + 0x2f8, 0x72c, WORD, 4},
	{Q5_UI + 0x308, 0x32c, WORD, 1},
	{Q5_UI + 0x30c, 0x348, WORD, 1},
	{Q5_UI + 0x310, 0x73c, WORD, 1},
	{Q5_UI + 0x31c, 0x748, WORD, 3},
	{Q5_UI + 0x330, 0x760, WORD, 3},
	{Q5_UI + 0x329, 0x770, BYTE, 2},
	{Q5_UI + 0x1e1, 0x778, BYTE, 2},
	{Q5_UI + 0x33d, 0x78c, BYTE, 3},
	{Q5_UI + 0x1ed, 0x7a4, BYTE, 1},
	{Q5_UI + 0x340, 0x7a8, BYTE, 1},
	{Q5_UI + 0x344, 0x7ac, WORD, 6},

	// Display timeout, probe points and preset temperatures.
	{Q5_UI + 0x1ee, 0x5bc, BYTE, 1},
	{Q5_UI + 0x1f0, 0x5bd, WORD, 1},
	{Q5_UI + 0x0c0, 0x7c4, BYTE, 1},
	{0x20001cd4, 0x7c5, WORD, 1},
	{Q5_UI + 0x1f4, 0x7c9, WORD, 6},
	{Q5_UI + 0x374, 0x7e1, WORD, 1},
	{Q5_UI + 0x058, 0x7e5, FLOAT_INTEGER, 2},
	{Q5_UI + 0x060, 0x5b4, FLOAT_INTEGER, 2},
	{Q5_UI + 0x219, 0x5c1, BYTE, 1}
};

static void transfer(const Setting *setting, int restore) {
	struct __attribute__((packed)) Word { uint32_t bits; };
	uintptr_t address = setting->live;
	unsigned format = setting->format;
	unsigned stride = format == BYTE || format == BYTE_IN_WORD ? 1 : 4;
	for (unsigned i = 0; i < setting->count; ++i, address += stride) {
		uint16_t cell = setting->cell + 4*i;
		if (restore) {
			if (format == BYTE) {
				Q5_U8(address) = Q5_U8(Q5_MIRROR + cell);
				continue;
			}
			uint32_t value = ((volatile struct Word *)(Q5_MIRROR + cell))->bits;
			if (format == BYTE_IN_WORD)
				Q5_U8(address) = value;
			else if (format == FLOAT_INTEGER)
				Q5_F32(address) = q5_int_to_float((int32_t)value);
			else
				Q5_U32(address) = value;
		} else if (format == BYTE) {
			uint8_t value = Q5_U8(address);
			q5_nv_write(cell, &value, 1);
			Q5_U8(Q5_MIRROR + cell) = value;
		} else {
			int32_t value;
			if (format == BYTE_IN_WORD)
				value = Q5_U8(address);
			else if (format == STORE_INTEGER || format == FLOAT_INTEGER)
				value = q5_float_to_int(Q5_F32(address));
			else
				value = Q5_I32(address);
			q5_nv_int32(cell, value);
		}
	}
}

// 0x3d8f8. The check uses the mirror after the write. Readback is discarded.
void q5_store_config_defaults(void) {
	unsigned attempts = 0;
	while (Q5_U32(Q5_MIRROR + PROBE_CELL) != PROBE_VALUE) {
		q5_nv_int32(PROBE_CELL, PROBE_VALUE);
		if (++attempts == 10) {
			for (;;) {
			}
		}
	}
	int restore = Q5_U32(Q5_MIRROR + VERSION_CELL) == VERSION;
	for (unsigned i = 0; i < sizeof(settings)/sizeof(settings[0]); ++i) {
		// The load path visits 0x608 before 0x604.
		if (restore && settings[i].cell == 0x604) {
			transfer(&settings[i+1], 1);
			transfer(&settings[i], 1);
			++i;
		} else {
			transfer(&settings[i], restore);
		}
	}
	if (!restore) {
		uint32_t version;
		q5_nv_int32(VERSION_CELL, VERSION);
		q5_nv_read(VERSION_CELL, &version, 4);
	}
}
