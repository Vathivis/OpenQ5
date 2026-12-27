#include "display_encoding.h"
#include "display_text.h"

// The stock decoder accepts at most three bytes. It masks continuation
// bytes without validating the prefix and returns 1 for other lead bytes.
unsigned q5_utf8_decode(const uint8_t *text) {
	unsigned c = text[0];
	if (c < 0x80)
		return c;
	if ((c & 0xe0) == 0xc0)
		return (c & 31) << 6 | (text[1] & 63);
	if ((c & 0xf0) == 0xe0)
		return (c & 15) << 12 | (text[1] & 63) << 6 | (text[2] & 63);
	return 1;
}

unsigned q5_utf8_size(const uint8_t *text) {
	if ((*text & 0xe0) == 0xc0)
		return 2;
	return (*text & 0xf0) == 0xe0 ? 3 : 1;
}

unsigned q5_utf8_encoded_size(unsigned code) {
	return code & 0xf800 ? 3 : code & 0xff80 ? 2 : 1;
}

unsigned q5_utf8_encode(uint8_t *out, unsigned code) {
	unsigned count = q5_utf8_encoded_size(code);
	if (count == 3) {
		out[0] = 0xe0 | (code >> 12);
		out[1] = 0x80 | ((code >> 6) & 63);
		out[2] = 0x80 | (code & 63);
	} else if (count == 2) {
		out[0] = 0xc0 | (code >> 6);
		out[1] = 0x80 | (code & 63);
	} else {
		*out = code;
	}
	return count;
}

unsigned q5_byte_decode(const uint8_t *text) {
	return *text;
}

unsigned q5_byte_size(const uint8_t *text) {
	(void)text;
	return 1;
}

unsigned q5_byte_encoded_size(unsigned code) {
	(void)code;
	return 1;
}

unsigned q5_byte_encode(uint8_t *out, unsigned code) {
	*out = code;
	return 1;
}

static unsigned file_code(const uint8_t **text, int *remaining) {
	unsigned code = *(*text)++;
	--*remaining;
	if (code >= 128) {
		code = (code << 8) | *(*text)++;
		--*remaining;
	}
	return code;
}

int q5_file_line_width(const uint8_t *text, int limit) {
	int width = 0;
	// Width consumes one more code when exactly zero bytes remain.
	if (text) {
		while (limit >= 0 && *text)
			width += q5_character_width(file_code(&text, &limit));
	}
	return width;
}

int q5_file_line_length(const uint8_t *text, int limit) {
	int bytes = 0;
	while (bytes < limit && text[bytes] && text[bytes] != '\n')
		bytes += text[bytes] >= 128 ? 2 : 1;
	return bytes;
}

void q5_file_line_draw(const uint8_t *text, int count) {
	while (count > 0)
		q5_text_character(file_code(&text, &count));
}
