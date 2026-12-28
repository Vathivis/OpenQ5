#include "sd_config_tail.h"
#include "display_menu.h"
#include "numbers.h"
#include "nv.h"
#include "report.h"
#include "settings.h"
#include "state.h"
#include "sd_spi_setup.h"
#include "format.h"
#include "numeric_convert.h"
#include "numeric_input.h"
#include "runtime.h"
#include "sd_remove.h"
#include "sd_rename.h"
#include "transfer_helpers.h"

typedef enum {
	CLOUD_PORT, BYTE_SETTING, TOOL_OFFSET, STANDBY_MODE, STANDBY_TIME,
	PROBE_PAIR, G33_RADIUS, FLASH_TEXT, TEST_MODE, PRESET
} ConfigKind;

typedef struct {
	const char *key;
	ConfigKind kind;
	uintptr_t live;
	uint16_t storage;
} ConfigField;

// Order matters. The original tries every key, even after an earlier match.
static const ConfigField config_fields[] = {
	{">cfg_cloud_port:", CLOUD_PORT, Q5_UI + 0x1d4, 0},
	{">cfg_insert_det_module", BYTE_SETTING, Q5_UI + 0x1e1, 0x778},
	{">cfg_filament_det_trigger_level", BYTE_SETTING, Q5_UI + 0x1e2, 0x77c},
	{">FEATURE_TWO_XSTEPPER", BYTE_SETTING, Q5_CONFIG + 0x121, 0x78c},
	{">FEATURE_TWO_YSTEPPER", BYTE_SETTING, Q5_CONFIG + 0x122, 0x790},
	{">FEATURE_TWO_ZSTEPPER", BYTE_SETTING, Q5_CONFIG + 0x123, 0x794},
	{">cfg_multiple_language", BYTE_SETTING, Q5_UI + 0x1ed, 0x7a4},
	{">Z_PROBE_ON_HIGH", BYTE_SETTING, Q5_CONFIG + 0x124, 0x7a8},
	{">EXT0_X_OFFSET", TOOL_OFFSET, Q5_CONFIG + 0x128, 0x7ac},
	{">EXT0_Y_OFFSET", TOOL_OFFSET, Q5_CONFIG + 0x12c, 0x7b0},
	{">EXT0_Z_OFFSET", TOOL_OFFSET, Q5_CONFIG + 0x130, 0x7b4},
	{">EXT1_X_OFFSET", TOOL_OFFSET, Q5_CONFIG + 0x134, 0x7b8},
	{">EXT1_Y_OFFSET", TOOL_OFFSET, Q5_CONFIG + 0x138, 0x7bc},
	{">EXT1_Z_OFFSET", TOOL_OFFSET, Q5_CONFIG + 0x13c, 0x7c0},
	{">cfg_Standby_mode", STANDBY_MODE, Q5_UI + 0x1ee, 0x5bc},
	{">cfg_Standby_gap_time", STANDBY_TIME, Q5_UI + 0x1f0, 0x5bd},
	{">cfg_endstop_high_diff1:", PROBE_PAIR, Q5_UI + 0x1f4, 0x7c9},
	{">cfg_endstop_high_diff2:", PROBE_PAIR, Q5_UI + 0x1fc, 0x7d1},
	{">cfg_endstop_high_diff3:", PROBE_PAIR, Q5_UI + 0x204, 0x7d9},
	{">cfg_G33_delta_radius", G33_RADIUS, Q5_CONFIG + 0x158, 0x7e1},
	{">cmd_delta_crazy:", FLASH_TEXT, 0, 0x137e},
	{">cmd_delta_normal:", FLASH_TEXT, 0, 0x144a},
	{">cfg_hardware_test_enable", TEST_MODE, Q5_UI + 0x1ec, 0},
	{">cfg_set_abs_nozzle_temp", PRESET, Q5_UI + 0x58, 0x7e5},
	{">cfg_set_abs_bed_temp", PRESET, Q5_UI + 0x5c, 0x7e9},
	{">cfg_set_pla_nozzle_temp", PRESET, Q5_UI + 0x60, 0x5b4},
	{">cfg_set_pla_bed_temp", PRESET, Q5_UI + 0x64, 0x5b8},
	{">message_version:", FLASH_TEXT, 0, 0x111a},
	{">message_board:", FLASH_TEXT, 0, 0x11e6},
	{">message_type:", FLASH_TEXT, 0, 0x12b2}
};

// The input is a padded line in a 1024-byte field. Text retains whitespace.
// The first coordinate has its own delimiter rules, even for a tab.
static const uint8_t *config_value(ConfigFile *f, const uint8_t *p, unsigned used,
		unsigned limit, int text, int coordinate) {
	q5_clear_bytes(f->value, sizeof(f->value));
	do {
		int c = *p;
		if (coordinate ? (c == ',' || c == ' ') : (c == '\r' || c == '\n' || c == '#'))
			break;
		if (text || coordinate || (c != ' ' && c != '\t'))
			f->value[used++] = c;
		++p;
	} while (used < limit);
	return p;
}

// 0x8004..0x8084. The key pointer arrives in R1. Its spelling is unknown.
void openq5_config_address_tail(ConfigFile *f,
		const uint8_t *line, const uint8_t *key, unsigned used) {
	const uint8_t *p = q5_string_find(line, key);
	if (p) {
		config_value(f, p + 21, used, 96, 0, 0);
		q5_string_copy_padded((uint8_t *)(Q5_UI + 0x174), (const uint8_t *)f->value, 96);
		Q5_U32(0x2000ce60) = 1;
	}
}

void openq5_config_save(void *context, ConfigStorage kind, uint16_t cell,
		const void *value, unsigned count) {
	(void)context;
	// A queued value can be unaligned, including the 32-bit cells.
	if (kind == CONFIG_TEXT) {
		q5_spi_write(value, cell, count);
	} else if (kind == CONFIG_BYTE) {
		q5_nv_write(cell, value, 1);
		Q5_U8(Q5_MIRROR + cell) = *(const uint8_t *)value;
	} else if (kind == CONFIG_FLOAT) {
		float number;
		__builtin_memcpy(&number, value, sizeof(number));
		q5_nv_float(cell, number);
	} else {
		int32_t number;
		__builtin_memcpy(&number, value, sizeof(number));
		q5_nv_int32(cell, number);
	}
}

static void config_byte(ConfigWriter out, uintptr_t live, uint16_t cell, uint8_t value) {
	Q5_U8(live) = value;
	value = Q5_U8(live);
	out.write(out.context, CONFIG_BYTE, cell, &value, sizeof(value));
}

static void config_integer(ConfigWriter out, uintptr_t live, uint16_t cell, uint32_t value) {
	Q5_U32(live) = value;
	value = Q5_U32(live);
	out.write(out.context, CONFIG_INT, cell, &value, sizeof(value));
}

static int hex_digit(int c) {
	if (c >= '0' && c <= '9')
		return c - '0';
	if (c >= 'a' && c <= 'f')
		return c - 'a' + 10;
	if (c >= 'A' && c <= 'F')
		return c - 'A' + 10;
	return -1;
}

// 0x8084..0x9538. The result represents the observed outgoing branch.
// -2 means no screen key, -1 means invalid digits, otherwise R0 is the byte.
// Tests provide the inherited counter and enough padding for the longest scan.
int openq5_config_line_tail(ConfigFile *f,
		const uint8_t *line, unsigned used) {
	return openq5_config_line_to(f, line, used, (ConfigWriter){openq5_config_save, 0});
}

int openq5_config_line_to(ConfigFile *f, const uint8_t *line, unsigned used, ConfigWriter out) {
	for (unsigned i = 0; i < sizeof(config_fields)/sizeof(*config_fields); ++i) {
		const ConfigField *field = &config_fields[i];
		const uint8_t *p = q5_string_find(line, (const uint8_t *)field->key);
		if (!p)
			continue;
		p += q5_string_length(field->key);
		int text = field->kind == FLASH_TEXT;
		int pair = field->kind == PROBE_PAIR;
		unsigned limit = pair || field->kind == CLOUD_PORT ? 20 : (text ? 200 : 201);
		p = config_value(f, p, used, limit, text, pair);
		used = 0;
		uintptr_t live = field->live;
		uint16_t cell = field->storage;
		switch (field->kind) {
		case CLOUD_PORT:
			Q5_U32(live) = q5_parse_uint(f->value, 0, 10);
			// Stock tests for a negative value and then for >= 100000.
			if (Q5_I32(live) < 0 && Q5_I32(live) >= 100000)
				Q5_U32(live) = 10086;
			Q5_U32(0x2000ce60) = 1;
			break;
		case BYTE_SETTING:
			config_byte(out, live, cell, q5_parse_uint(f->value, 0, 10));
			break;
		case TOOL_OFFSET: {
			Q5_F32(live) = q5_double_to_float(q5_parse_double(f->value, 0, 0));
			float value = Q5_F32(live);
			out.write(out.context, CONFIG_FLOAT, cell, &value, sizeof(value));
			break;
		}
		case STANDBY_MODE:
			config_byte(out, live, cell, q5_double_to_int(q5_parse_double(f->value, 0, 0)));
			break;
		case STANDBY_TIME:
			config_integer(out, live, cell, q5_double_to_uint(q5_parse_double(f->value, 0, 0)));
			break;
		case PROBE_PAIR:
			config_integer(out, live, cell, q5_parse_uint(f->value, 0, 10));
			config_value(f, p + 1, 0, 20, 0, 0);
			config_integer(out, live + 4, cell + 4, q5_parse_uint(f->value, 0, 10));
			break;
		case G33_RADIUS:
			config_integer(out, live, cell, q5_parse_uint(f->value, 0, 10));
			break;
		case FLASH_TEXT:
			out.write(out.context, CONFIG_TEXT, cell, f->value, q5_string_length(f->value) + 1);
			break;
		case TEST_MODE:
			Q5_U8(live) = q5_parse_uint(f->value, 0, 10);
			break;
		case PRESET: {
			Q5_F32(live) = q5_double_to_float(q5_parse_double(f->value, 0, 0));
			int32_t value = q5_float_to_int(Q5_F32(live));
			out.write(out.context, CONFIG_INT, cell, &value, sizeof(value));
			break;
		}
		}
	}
	const uint8_t *screen = q5_string_find(line, (const uint8_t *)">cfg_screen_overturn_180:0");
	if (!screen)
		return -2;
	// Skip a single character after the 0. No check for 'x' in this block.
	int high = hex_digit(screen[27]);
	if (high < 0)
		return -1;
	int low = hex_digit(screen[28]);
	return low < 0 ? -1 : (high << 4) + low;
}

// 0x9538..0x956a. A separate continuation with two supplied path pointers.
unsigned openq5_config_finish_file(ConfigFile *f) {
	uint8_t path[40];
	q5_file_close(&f->file);
	q5_format(path, (const uint8_t *)"1:/%s", f->saved_name);
	q5_fat_unlink((const char *)path);
	return q5_fat_rename(f->source_name, f->saved_name);
}
