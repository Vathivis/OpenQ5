#include "sd_config_init.h"
#include "boundaries.h"
#include "display_menu.h"
#include "numbers.h"
#include "nv.h"
#include "report.h"
#include "sd_config_defaults.h"
#include "sd_name_io.h"
#include "sd_print_state.h"
#include "sd_spi_setup.h"
#include "settings.h"
#include "state.h"
#include "sd_config_tail.h"

#define BYTE_AT(n) Q5_U8(Q5_UI + (n))
#define WORD_AT(n) Q5_U32(Q5_UI + (n))
#define FLOAT_AT(n) Q5_F32(Q5_UI + (n))

static void display_defaults(void) {
	FLOAT_AT(0x50) = 180;
	FLOAT_AT(0x4c) = 180;
	FLOAT_AT(0x54) = 50;
	FLOAT_AT(0x80) = 1;
	for (unsigned i = 0x74; i <= 0x78; i += 2)
		Q5_U16(Q5_UI + i) = 100;
	BYTE_AT(0x7a) = 1;
	BYTE_AT(0x7c) = 1;
	BYTE_AT(0x7b) = 5;
	BYTE_AT(0x6f) = 1;
	Q5_U16(Q5_UI + 0x7e) = 3000;
	BYTE_AT(0) = 1;
	BYTE_AT(0x84) = 3;
	BYTE_AT(0x92) = 0;
	BYTE_AT(0x93) = 0;
	WORD_AT(4) = 0;
	WORD_AT(8) = 0xffffff;
	WORD_AT(0xc) = 0;
	WORD_AT(0x10) = 0xffffff;
	WORD_AT(0x14) = 0xffffff;
	WORD_AT(0x18) = 0;
	WORD_AT(0x1c) = 0;
	WORD_AT(0x20) = 0xffffff;
	Q5_U16(Q5_UI + 0x98) = 10;
	BYTE_AT(0x9a) = 0;
	BYTE_AT(0x9b) = 1;
	BYTE_AT(0x9c) = 1;
	BYTE_AT(0x9d) = 0;
	BYTE_AT(0x9f) = 0;
	BYTE_AT(0xc0) = 0;
	WORD_AT(0xb0) = 200;
	WORD_AT(0xa0) = 1000;
	WORD_AT(0xa8) = 100;
	WORD_AT(0xb4) = 200;
	WORD_AT(0xa4) = 1000;
	WORD_AT(0xac) = 100;
	BYTE_AT(0x1d8) = 0;
	WORD_AT(0x1dc) = 0;
	BYTE_AT(0x1e0) = 0;
	BYTE_AT(0x1e1) = 0;
	BYTE_AT(0x1e2) = 0;
	BYTE_AT(0x1ec) = 0;
	BYTE_AT(0x1ed) = 1;
	FLOAT_AT(0x58) = 240;
	FLOAT_AT(0x5c) = 60;
	FLOAT_AT(0x60) = 210;
	FLOAT_AT(0x64) = 50;
	BYTE_AT(0x1ee) = 0;
	WORD_AT(0x1f0) = 0;
}

// Q5_CONFIG begins at UI + 0x21c. Keep the writes in application order.
static void motion_defaults(void) {
	WORD_AT(0x21c) = 115200;
	BYTE_AT(0x220) = 0;
	BYTE_AT(0x290) = 1;
	BYTE_AT(0x291) = 1;
	for (unsigned i = 0x221; i <= 0x223; ++i)
		BYTE_AT(i) = 1;
	static const float axes[] = {
		78.74f, 78.74f, 400, 90, 90, // Steps per mm, XYZ and both tools.
		200, 200, 20, 50, 50,        // Maximum speed.
		1000, 1000, 100, 1000, 1000, // Print acceleration.
		1000, 1000, 100,             // Travel acceleration.
		40, 40, 2,                   // Homing feed.
		150, 275, 150, 260, 120
	};
	for (unsigned i = 0; i < sizeof(axes)/sizeof(axes[0]); ++i)
		FLOAT_AT(0x228 + 4*i) = axes[i];
	BYTE_AT(0x292) = 1;
	BYTE_AT(0x293) = 0;
	for (unsigned i = 0x294; i <= 0x297; ++i)
		BYTE_AT(i) = 1;
	for (unsigned i = 0; i < 3; ++i)
		BYTE_AT(0x298 + i) = 255;
	for (unsigned i = 0; i < 3; ++i)
		FLOAT_AT(0x29c + 4*i) = 230;
	for (unsigned i = 0; i < 3; ++i)
		FLOAT_AT(0x2a8 + 4*i) = 0;
	static const uint8_t inputs[] = {1, 0, 1, 0, 0, 1};
	for (unsigned i = 0; i < 18; ++i)
		BYTE_AT(0x2b4 + i) = inputs[i/3];
	FLOAT_AT(0x2c8) = 115;
	FLOAT_AT(0x2cc) = 180;
	FLOAT_AT(0x2d0) = 300;
	BYTE_AT(0x2d8) = 0;
	BYTE_AT(0x2d9) = 0;
	FLOAT_AT(0x2dc) = 39.91f;
	FLOAT_AT(0x2f8) = 28.5f;
	FLOAT_AT(0x2fc) = 25.5f;
	FLOAT_AT(0x300) = 157.6f;
	FLOAT_AT(0x304) = 5;
	FLOAT_AT(0x308) = 80;
	FLOAT_AT(0x30c) = 200;
	FLOAT_AT(0x310) = 0;
	BYTE_AT(0x314) = 0;
}

static void leveling_defaults(void) {
	BYTE_AT(0xc1) = 0;
	BYTE_AT(0xc2) = 4;
	static const int points[] = {50, 50, 180, 50, 180, 180, 50, 180, 105, 105};
	for (unsigned i = 0; i < 10; ++i)
		WORD_AT(0xc4 + 4*i) = points[i];
	WORD_AT(0xec) = 1500;
	WORD_AT(0xf0) = 3000;
	for (unsigned i = 0x315; i <= 0x319; ++i)
		BYTE_AT(i) = 0;
	BYTE_AT(0x329) = 3;
	BYTE_AT(0x32a) = 3;
	for (unsigned i = 0; i < 2; ++i) {
		unsigned base = i ? 0x32b : 0x31a;
		BYTE_AT(base) = 230;
		BYTE_AT(base + 1) = 40;
		FLOAT_AT(0x31c + 20*i) = 24;
		FLOAT_AT(0x320 + 20*i) = 0.88f;
		FLOAT_AT(0x324 + 20*i) = 80;
		BYTE_AT(0x328 + 20*i) = 255;
	}
	BYTE_AT(0x33d) = 0;
	BYTE_AT(0x33e) = 0;
	BYTE_AT(0x33f) = 0;
	BYTE_AT(0x340) = 1;
	for (unsigned i = 0; i < 6; ++i)
		WORD_AT(0x344 + 4*i) = 0;
	for (unsigned i = 0; i < 3; ++i)
		Q5_U32(0x20001ccc + 4*i) = 0;
	static const int probe[] = {-100, -60, 100, -60, 0, 100};
	for (unsigned i = 0; i < 6; ++i)
		WORD_AT(0x1f4 + 4*i) = probe[i];
	WORD_AT(0x374) = 80;
	WORD_AT(0x20c) = 0;
	FLOAT_AT(0x210) = 0.1f;
	FLOAT_AT(0x214) = 0.1f;
	BYTE_AT(0x219) = 0;
	Q5_U8(0x2000c628) = 2;
}

static void config_after_request(void);

// 0x3f30a. The call at 0x3f6f8 leaves the mapped application.
void q5_config_init(void) {
	display_defaults();
	motion_defaults();
	leveling_defaults();
	q5_store_config_defaults();
	if (openq5_resume(OPENQ5_CONFIG_FILE, Q5_PRINT_STATE))
		config_after_request();
}

static void tool_offsets(void) {
	WORD_AT(0x344) = 0;
	WORD_AT(0x348) = 0;
	WORD_AT(0x34c) = 0;
	WORD_AT(0x358) = 0;
	for (unsigned i = 0; i < 6; ++i) {
		float steps = FLOAT_AT(0x228 + 4*(i % 3));
		float offset = FLOAT_AT(0x344 + 4*i);
		WORD_AT(0x35c + 4*i) = q5_float_to_int(q5_float_multiply(steps, offset));
	}
	static const uint16_t cells[] = {0xe7, 0xeb, 0x122, 0x14b, 0x14f, 0x186};
	struct __attribute__((packed)) Word { uint32_t bits; };
	for (unsigned i = 0; i < 6; ++i) {
		uint16_t cell = cells[i];
		if (WORD_AT(0x35c + 4*i) != ((volatile struct Word *)(Q5_MIRROR + cell))->bits)
			q5_nv_int32(cell, WORD_AT(0x35c + 4*i));
	}
	if (!BYTE_AT(0x1ed) && BYTE_AT(0x85)) {
		BYTE_AT(0x84) = BYTE_AT(0x85);
		uint8_t code = BYTE_AT(0x84);
		q5_nv_write(0x608, &code, 1);
		Q5_U8(Q5_MIRROR + 0x608) = code;
	}
	if (BYTE_AT(0x290) == 2) {
		BYTE_AT(0x33d) = 0;
		BYTE_AT(0x33e) = 0;
		(void)BYTE_AT(0x33f);
	}
}

static void script(uint32_t address, const char *line) {
	q5_spi_write(line, address, (uint16_t)(q5_string_length(line) + 1));
}

// 0x3f6fc. An isolated application section with its own initial RAM.
__attribute__((used)) static void config_after_request(void) {
	tool_offsets();
	uint32_t marker = 0;
	q5_spi_read((void *)(Q5_UI + 0x414), 0x600000, 4);
	q5_spi_read(&marker, 0, 4);
	if (marker == 0xaa558761)
		return;
	script(0x854, "M84;");
	script(0x920, "G28;G32 S2");
	script(0x920, "M81;");
	for (unsigned i = 0; i < 7; ++i)
		script(4 + 0xcc*i, "G28;");
}
