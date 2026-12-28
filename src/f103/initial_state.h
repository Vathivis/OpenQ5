#ifndef OPENQ5_INITIAL_STATE_H
#define OPENQ5_INITIAL_STATE_H

#include "display_menu.h"
#include "display_qr_grid.h"
#include "report.h"
#include "runtime.h"
#include "state.h"
#include "travel.h"

// Startup RAM for the 2.5 Q5 application. Resource IDs preserve the addresses
// stored in RAM. They do not include any vendor fonts, images or program code.
static void initial_qr_state(void) {
	// Each polynomial has one byte per parity word and four-byte alignment.
	uintptr_t row = Q5_RESOURCE(0x71158);
	for (unsigned n = 7; n <= 68; ++n) {
		if ((n < 15 && (n-7) % 3) || (n > 18 && (n & 1)))
			continue;
		Q5_U32(Q5_QR + 0x1bc + 4*n) = row;
		row += (n + 3) & ~3u;
	}
	// The panel stores a seven-row finder and a five-row alignment pattern.
	for (unsigned width = 5; width <= 7; width += 2) {
		uintptr_t addr = Q5_QR + (width == 7 ? 0x60c : 0x614);
		unsigned full = (1u << width) - 1;
		unsigned edges = 1u | (1u << (width-1));
		for (unsigned y = 0; y < width; ++y) {
			unsigned bits = edges;
			if (y == 0 || y+1 == width)
				bits = full;
			else if (y >= 2 && y+2 < width)
				bits |= ((1u << (width-4)) - 1) << 2;
			Q5_U8(addr+y) = bits;
		}
	}
}

static void initial_clocks(void) {
	for (unsigned i = 0; i < 4; ++i) {
		Q5_U8(0x20002844+i) = i+1;
		Q5_U8(0x20002848+i) = Q5_U8(0x20002860+i) = i+1;
		Q5_U8(0x2000284c+i) = Q5_U8(0x20002864+i) = i+6;
		Q5_U8(0x20002850+i) = 2*(i+1);
	}
	Q5_U32(0x20002854) = 72000000;
	Q5_U32(0x200026dc) = 8; // PWM resolution
}

static void initial_panel(void) {
	Q5_U32(0x20001a40) = Q5_RESOURCE(0x6d55c);
	Q5_U32(0x20001a44) = Q5_RESOURCE(0x6d578);
	Q5_U8(0x20001ac1) = 1;
	Q5_U32(0x20002798) = 360;
	Q5_U32(0x2000279c) = 3960;
	Q5_U32(0x200027a0) = 100;
	Q5_U32(0x200027a4) = 4000;

	// Button colors, font, alignment and the initial jog distance.
	Q5_I32(0x200027c0) = Q5_I32(0x200027c4) = -1;
	Q5_U32(0x200027c8) = 0xaaaaaa;
	Q5_U32(0x200027cc) = 0xffffff;
	Q5_U32(0x200027d0) = 0xd3d3d3;
	Q5_U32(0x200027dc) = 0x404040;
	Q5_U32(0x200027e0) = Q5_U32(0x20002898) = Q5_RESOURCE(0x6ed4c);
	Q5_U32(0x200027e4) = 14;
	Q5_F32(0x20002800) = 0.1f;

	// All three descriptors initially share a single RGB565 pixel buffer.
	static const uint8_t sizes[][2] = {{78, 104}, {32, 35}, {60, 50}};
	for (unsigned i = 0; i < 3; ++i) {
		uintptr_t image = 0x20002804 + 20*i;
		Q5_U16(image) = sizes[i][0];
		Q5_U16(image + 2) = sizes[i][1];
		Q5_U16(image + 4) = 160;
		Q5_U16(image + 6) = 16;
		Q5_U32(image + 8) = 0x200028b8;
		Q5_U32(image + 16) = Q5_RESOURCE(0x73134);
	}
	q5_string_copy((char *)0x20002868, "bmp_logo.bin");
	Q5_U32(0x200028a4) = Q5_RESOURCE(0x72ec0);
	Q5_U8(0x200028a8) = 1;
	Q5_U32(0x200028ac) = Q5_RESOURCE(0x71ed4);
}

static void initial_files(void) {
	q5_string_copy((char *)0x20001ce0, "1:/mks_pft.sys");
	q5_string_copy((char *)0x20002268, "notValid");
	q5_string_copy((char *)0x20002774, "1:/mks_test.txt");
	q5_string_copy((char *)0x2000278c, "SD TEST!");
	Q5_U8(0x20002446) = 0xff;
	Q5_U32(0x200025dc) = 0x2000cb5f;
	q5_fill_bytes((void *)0x200025fc, 8, 0xff);
	q5_fill_bytes((void *)0x20002628, 6, 0xff);
	Q5_U32(0x20002888) = 1;
	Q5_U8(0x2000288c) = 0xff;
	Q5_U8(0x2000288d) = 1;
	Q5_U8(0x200028b4) = 1;
}

static void initial_globals(void) {
	// Leave the two alignment bytes between data and BSS unchanged.
	q5_clear_bytes((void *)0x20000000, 0x28b6);
	Q5_U32(0x20000ccc) = 360000;
	Q5_U32(0x20000cd0) = 115200;
	Q5_I32(0x20000cec) = Q5_I32(0x2000287c) = 9999999;
	Q5_I32(0x20000cf4) = -1;
	Q5_U8(Q5_HEATERS+0x21) = 0xff;
	Q5_DEBUG = 6;
	Q5_U32(0x20002038) = 1;
	Q5_F32(0x20002040) = 1;
	Q5_U32(0x20002048) = 30000;
	for (unsigned i = 0; i < 4; ++i)
		Q5_F32(0x200020ec + i*4) = Q5_UNCHANGED;
	Q5_F32(0x200020fc) = -1;
	Q5_U8(0x20002303) = 1;
	Q5_U32(0x20002894) = 2000;
	Q5_U32(0x200028a0) = 0x2000ce80;
	Q5_U8(0x200028b5) = 5;
	initial_clocks();
	initial_files();
	initial_panel();
	initial_qr_state();
}

#endif
