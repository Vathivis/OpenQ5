#include "display_text.h"
#include "display_text_io.h"
#include "display_draw.h"
#include "registers.h"

typedef struct {
	int (*width)(const uint8_t *, int);
	int (*length)(const uint8_t *, int);
	void (*draw)(const uint8_t *, int);
} LineOps;

typedef struct {
	void (*draw)(unsigned);
	int (*width)(unsigned);
	uint32_t reserved[2];
	const LineOps *line;
	uint8_t height, distance;
	int8_t scale_x, scale_y;
} Font;

typedef struct {
	unsigned (*decode)(const uint8_t *);
	unsigned (*size)(const uint8_t *);
} Encoding;

#include "display_text_bindings.h"

typedef void (*Observer)(unsigned);
#define FONT (*(const Font *volatile *)(Q5_DRAW + 0x18))
#define ENCODING display_encoding(Q5_U32(Q5_DRAW + 0x1c))
#define ORIGIN Q5_U16(Q5_DRAW + 0x20)
#define X Q5_U16(Q5_DRAW + 0x22)
#define Y Q5_U16(Q5_DRAW + 0x24)
#define ALIGNMENT Q5_U16(Q5_DRAW + 0x2c)
#define DX Q5_I32(Q5_DRAW + 0x40)
#define DY Q5_I32(Q5_DRAW + 0x44)

int q5_text_position(int x, int y) {
	X = x;
	Y = y;
	return 0;
}

static void glyph(unsigned code) {
	display_glyph(FONT->draw, code);
	Observer observe = *(Observer volatile *)0x2000ce48;
	if (observe)
		observe(code);
}

void q5_text_character(unsigned code) {
	if (code == '\n') {
		Y += q5_text_spacing();
		X = ORIGIN;
	} else if (code != '\r') {
		glyph(code);
	}
}

int q5_text_baseline(void) {
	switch (ALIGNMENT & 12) {
	case 0: return 0;
	case 4: return FONT->height - 1;
	default: return FONT->height / 2;
	}
}

int q5_text_spacing(void) {
	const Font *font = FONT;
	return font->distance * font->scale_y;
}

int q5_character_width(unsigned code) {
	return display_width(FONT->width, code);
}

unsigned q5_next_character(const uint8_t **cursor) {
	const uint8_t *start = *cursor;
	unsigned code = ENCODING->decode(start);
	*cursor = start + ENCODING->size(start);
	return code;
}

unsigned q5_text_bytes(const uint8_t *text, unsigned count) {
	unsigned bytes = 0;
	while (count--)
		bytes += ENCODING->size(text + bytes);
	return bytes;
}

int q5_line_length(const uint8_t *text, int limit) {
	if (!text)
		return 0;
	const LineOps *line = display_lines(FONT->line);
	if (line)
		return line->length(text, limit);
	int length = 0;
	while (length < limit) {
		unsigned code = q5_next_character(&text);
		if (!code || code == '\n')
			break;
		++length;
	}
	return length;
}

int q5_line_width(const uint8_t *text, int count) {
	if (!text)
		return 0;
	const LineOps *line = display_lines(FONT->line);
	if (line)
		return line->width(text, count);
	int width = 0;
	for (int i = 0; i < count; ++i)
		width += q5_character_width(q5_next_character(&text));
	return width;
}

int q5_rect_overlaps(const int16_t *a, const int16_t *b) {
	return b[3] >= a[1] && a[3] >= b[1] && b[2] >= a[0] && a[2] >= b[0];
}

static void draw_run(const uint8_t *text, int count, const int16_t *bounds) {
	const int16_t *clip = (const int16_t *)Q5_U32(Q5_DRAW + 0x10);
	if (clip && !q5_rect_overlaps(clip, bounds))
		return;
	const LineOps *line = display_lines(FONT->line);
	if (line) {
		line->draw(text, count);
		return;
	}
	for (int i = 0; i < count; ++i)
		glyph(q5_next_character(&text));
}

void q5_draw_line_text(const uint8_t *text, int count, const int16_t *bounds) {
	if (Q5_U32(0x2000ce4c)) {
		// Stock passes no bounds for a custom target. Its local rectangle
		// is uninitialized. Use an empty area if this target also sets a clip.
		int16_t empty[4] = {0, 0, -1, -1};
		if (q5_visible_first(0)) {
			do {
				draw_run(text, count, empty);
			} while (q5_visible_next());
		}
		return;
	}
	int16_t area[4] = {bounds[0] + DX, bounds[1] + DY, bounds[2] + DX, bounds[3] + DY};
	if (q5_visible_first(area)) {
		do {
			q5_text_position(area[0], area[1]);
			draw_run(text, count, area);
		} while (q5_visible_next());
	}
	X -= DX;
	Y -= DY;
}

void q5_draw_text(const uint8_t *text) {
	if (!text)
		return;
	int spacing = q5_text_spacing();
	int start = (int16_t)X;
	int baseline = q5_text_baseline();
	Y -= baseline;
	while (*text) {
		int count = q5_line_length(text, 0x7fff);
		int width = q5_line_width(text, count);
		int align = ALIGNMENT & 3;
		X -= align == 1 ? width : align == 2 ? width / 2 : 0;
		int16_t bounds[4] = {X, Y, X + width - 1, Y + spacing - 1};
		q5_draw_line_text(text, count, bounds);
		Y = bounds[1];
		text += q5_text_bytes(text, count);
		if (*text == '\n' || *text == '\r') {
			align = ALIGNMENT & 3;
			X = align == 1 || align == 2 ? start : ORIGIN;
			if (*text == '\n')
				Y += spacing;
		} else {
			X = bounds[0] + width;
		}
		if (!*text++)
			break;
	}
	Y += baseline;
	ALIGNMENT &= ~3;
}

void q5_text_background(unsigned rgb) {
	q5_draw_background(rgb);
}

void q5_text_foreground(unsigned rgb) {
	q5_draw_foreground(rgb);
}

void q5_draw_text_at(const uint8_t *text, int x, int y) {
	q5_text_position(x, y);
	q5_draw_text(text);
}
