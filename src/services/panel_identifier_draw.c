// OpenQ5 panel replacement only. Use with the isolated encoder.
#include "panel_identifier_draw.h"
#include "display_print_page.h"
#include "display_text.h"

static void label(uint8_t *text, int left) {
	// Keep the raw bytes in the QR code. The label is one printable line
	// and must fit inside the rectangle cleared on the next refresh.
	int remaining = 201 - left;
	for (unsigned i = 0; text[i]; ++i) {
		if (text[i] < 32 || text[i] > 126)
			text[i] = '?';
		int width = q5_character_width(text[i]);
		if (width > remaining) {
			text[i] = 0;
			break;
		}
		remaining -= width;
	}
	q5_draw_text_at(text, left, 200);
}

int openq5_identifier_draw(OpenQ5IdentifierCache *cache,
		const uint8_t field[OPENQ5_IDENTIFIER_LENGTH], int opening) {
	uint8_t text[OPENQ5_IDENTIFIER_LENGTH + 1];
	int changed = opening, ended = 0;
	for (int i = 0; i < OPENQ5_IDENTIFIER_LENGTH; ++i) {
		text[i] = ended ? 0 : field[i];
		ended = !text[i];
		if (!changed && cache->field[i] != text[i])
			changed = 1;
	}
	text[OPENQ5_IDENTIFIER_LENGTH] = 0;
	if (!changed)
		return text[0] != 0;
	// GUI allocation can move an object. Finish touching its extra bytes
	// before entering any of the drawing routines.
	for (int i = 0; i < OPENQ5_IDENTIFIER_LENGTH; ++i)
		cache->field[i] = text[i];

	q5_text_background(0xffffff);
	q5_text_foreground(0xffffff);
	q5_gui_fill(10, 35, 200, 225);
	q5_text_foreground(0);
	if (!text[0])
		return 0;

	OpenQ5Identifier image;
	unsigned size = openq5_identifier_encode(&image, text);
	// The original 21 by 21 image is 126 pixels wide. Use 125 pixels for
	// the 25 by 25 image to leave four blank modules before the label.
	int pitch = size == 21 ? 6 : 5;
	for (unsigned x = 0; x < size; ++x) {
		for (unsigned y = 0; y < size; ++y) {
			if (openq5_identifier_dark(&image, x, y)) {
				int left = 40 + pitch * x, top = 55 + pitch * y;
				q5_gui_fill(left, top, left + pitch - 1, top + pitch - 1);
			}
		}
	}
	label(text, opening ? 15 : 10);
	return size != 0;
}
