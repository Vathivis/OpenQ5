#ifndef OPENQ5_DISPLAY_TEXT_BINDINGS_H
#define OPENQ5_DISPLAY_TEXT_BINDINGS_H

#include "display_encoding.h"
#include "display_fixed.h"
#include "display_proportional.h"
#include "display_menu.h"

// Include after the private LineOps and Encoding types in display_text.c.
// Select built-in methods by opaque token. Other callbacks remain callable.
static inline const Encoding *display_encoding(uintptr_t token) {
	static const Encoding utf8 = {q5_utf8_decode, q5_utf8_size};
	static const Encoding single = {q5_byte_decode, q5_byte_size};
	switch (token) {
	case Q5_RESOURCE(0x395b8): return &utf8;
	case Q5_RESOURCE(0x4b094): return &single;
	default: return (const Encoding *)token;
	}
}

static inline const LineOps *display_lines(const LineOps *ops) {
	static const LineOps file = {q5_file_line_width, q5_file_line_length, q5_file_line_draw};
	return (uintptr_t)ops == Q5_RESOURCE(0x7310c) ? &file : ops;
}

static inline void display_glyph(void (*draw)(unsigned), unsigned code) {
	switch ((uintptr_t)draw) {
	case Q5_CALLBACK(0x7282c): q5_fixed_glyph(code); break;
	case Q5_CALLBACK(0x72258):
		// Native callers have no stock R7. Use the external glyph scratch area.
		q5_proportional_glyph(code, (void *)0x2000cd30);
		break;
	default: draw(code); break;
	}
}

static inline int display_width(int (*width)(unsigned), unsigned code) {
	switch ((uintptr_t)width) {
	case Q5_CALLBACK(0x7295e): return q5_fixed_width(code);
	case Q5_CALLBACK(0x723c4): return q5_proportional_width(code);
	default: return width(code);
	}
}

#endif
