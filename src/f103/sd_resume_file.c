#include "sd_resume_file.h"
#include "sd_print_state.h"
#include "sd_open.h"
#include "numeric_input.h"
#include "numbers.h"
#include "nv.h"
#include "runtime.h"
#include "settings.h"
#include "transfer_helpers.h"

enum { LINE_BYTES = 100, FIELD_BYTES = 10 };

// Each search starts at the beginning. A duplicate key uses the first match.
static int field(const uint8_t *line, const char *key, char *out) {
	const uint8_t *cursor = q5_string_find(line, (const uint8_t *)key);
	if (!cursor)
		return 0;
	while (*key++)
		++cursor;
	unsigned n = 0;
	while (n < FIELD_BYTES && cursor[n] && cursor[n] != '|') {
		out[n] = cursor[n];
		++n;
	}
	out[n] = 0;
	return 1;
}

// Only the 32-bit stores perform a readback. The feed rate is unaligned.
static void store_byte(unsigned offset, uint8_t value) {
	q5_nv_write(offset, &value, 1);
	Q5_U8(Q5_MIRROR + offset) = value;
}

static void store_halfword(unsigned offset, uint16_t value) {
	struct __attribute__((packed)) Halfword { uint16_t value; };
	q5_nv_write(offset, &value, 2);
	((volatile struct Halfword *)(Q5_MIRROR + offset))->value = value;
}

static void save_z(float z) {
	q5_nv_float(0x461, z);
	Q5_CURRENT(2) = z;
	Q5_LAST_MM(2) = z;
	int32_t steps = q5_float_to_int(q5_float_multiply(z, Q5_STEPS_PER_MM(2)));
	Q5_PLANNED(2) = steps;
	Q5_DESTINATION(2) = steps;
}

// 0x0fea4. A successful open sets the scan marker even on a failed read.
void q5_load_resume_file(void) {
	if (q5_file_open(Q5_RESUME_FILE, Q5_RESUME_PATH, Q5_FILE_READ))
		return;
	uint8_t line[LINE_BYTES + 1];
	uint32_t count;
	q5_clear_bytes(line, sizeof(line));
	q5_file_read(Q5_RESUME_FILE, line, LINE_BYTES, &count);

	char text[FIELD_BYTES + 1];
	if (field(line, "P:", text))
		q5_nv_int32(0x470, q5_parse_uint(text, 0, 10));
	if (field(line, "T0:", text))
		store_halfword(0x46c, q5_parse_uint(text, 0, 10));
	if (field(line, "T1:", text))
		store_halfword(0x46e, q5_parse_uint(text, 0, 10));
	if (field(line, "B:", text))
		store_byte(0x46b, q5_parse_uint(text, 0, 10));
	if (field(line, "FanSp:", text))
		store_byte(0x494, q5_parse_uint(text, 0, 10));
	if (field(line, "h:", text))
		store_halfword(0x496, q5_parse_uint(text, 0, 10));
	if (field(line, "m:", text))
		store_byte(0x49a, q5_parse_uint(text, 0, 10));
	if (field(line, "Z:", text))
		save_z(q5_double_to_float(q5_parse_double(text, 0, 0)));
	if (field(line, "F:", text))
		store_halfword(0x469, q5_parse_uint(text, 0, 10));
	if (field(line, "C:", text))
		Q5_U8(Q5_U32(0x20001748)) = q5_parse_uint(text, 0, 10);
	q5_file_close(Q5_RESUME_FILE);
	store_byte(0x44c, Q5_RESUME_SCAN);
}
