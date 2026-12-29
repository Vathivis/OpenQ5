// OpenQ5 framing for the known Q5 settings tail and optional RAM mappings.
#include "settings_reader.h"
#include "display_menu.h"
#include "runtime.h"
#include "sd_config_tail.h"
#include "sd_open.h"
#include "sd_print_state.h"
#ifdef OPENQ5_CHECK_SAMPLES
#include "simulated_stop.h"
#endif

enum { LINE_BYTES = 1024, MAX_INPUT = 740, PENDING_BYTES = 1536 };

// Store the requests in file order, including repeated keys. Five text
// records of 201 bytes and all numeric outputs fit together. An excess of
// duplicate records rejects the whole file before the first write.
typedef struct {
	unsigned used;
	uint8_t bytes[PENDING_BYTES];
} Pending;

static void collect(void *context, ConfigStorage kind, uint16_t cell,
		const void *value, unsigned count) {
	Pending *changes = context;
	if (count > UINT8_MAX || changes->used + 4 + count > PENDING_BYTES) {
		changes->used = PENDING_BYTES + 1;
		return;
	}
	uint8_t *p = changes->bytes + changes->used;
	p[0] = kind;
	p[1] = count;
	p[2] = cell;
	p[3] = cell >> 8;
	q5_copy_bytes(p + 4, value, count);
	changes->used += 4 + count;
}

static void commit(const Pending *changes) {
	for (unsigned i = 0; i < changes->used; ) {
		const uint8_t *p = changes->bytes + i;
		uint16_t cell = p[2] | (p[3] << 8);
		openq5_config_save(0, p[0], cell, p + 4, p[1]);
		i += 4 + p[1];
	}
}

static OpenQ5SettingsStatus read_lines(ConfigFile *input, unsigned options, Pending *changes) {
	// Keep the same padded input as the stock fragment tests. The parser
	// can scan past a delimiter for the second member of a coordinate.
	uint8_t block[128], line[LINE_BYTES];
	unsigned used = 0;
	int first = 1;
	for (;;) {
		uint32_t count;
		if (q5_file_read(&input->file, block, sizeof(block), &count))
			return OPENQ5_SETTINGS_READ;
		int eof = !count;
		if (eof) {
			if (!used)
				return OPENQ5_SETTINGS_OK;
			// Complete the last line even when it has no final LF.
			block[count++] = '\n';
		}
		// A text editor can put a UTF-8 signature before the first key.
		// Recognize it only at the start of the file.
		unsigned start = first && count >= 3 && block[0] == 0xef &&
			block[1] == 0xbb && block[2] == 0xbf ? 3 : 0;
		first = 0;
		for (unsigned i = start; i < count; ++i) {
			uint8_t byte = block[i];
			if (!byte || used == MAX_INPUT)
				return OPENQ5_SETTINGS_LINE;
			line[used++] = byte;
			if (byte == '\n') {
				// The original tail searches the whole buffer for keys.
				// Never pass it disabled options or examples in comments.
				// Validate the full physical line before cutting it here.
				for (unsigned j = 0; j < used; ++j) {
					if (line[j] == '#') {
						line[j] = '\n';
						used = j + 1;
						break;
					}
				}
				q5_clear_bytes(line + used, sizeof(line) - used);
				if (options & OPENQ5_SCALARS)
					openq5_apply_setting(line);
				if (options & OPENQ5_DISPLAY_FIELDS)
					openq5_apply_display_setting(line);
				// The screen byte is an exit value in the known code. Its
				// destination lies outside that code, so do not apply it.
				if (options & OPENQ5_STAGE_WRITES) {
					(void)openq5_config_line_to(input, line, 0, (ConfigWriter){collect, changes});
					if (changes->used > PENDING_BYTES)
						return OPENQ5_SETTINGS_CAPACITY;
				} else {
					(void)openq5_config_line_tail(input, line, 0);
				}
				used = 0;
			}
		}
		if (eof)
			return OPENQ5_SETTINGS_OK;
	}
}

static int missing_table(unsigned type) {
	return (type >= 5 && type <= 7) || (type >= 50 && type <= 52);
}

static OpenQ5SettingsStatus check_startup(unsigned options) {
	// Match the channels initialized by q5_init_heater_channels. The
	// display override in q5_main can enable the bed after this point.
	unsigned tools = Q5_U8(Q5_CONFIG + 0x74);
	int diagnostics = Q5_U8(Q5_UI + 0x1ec) == 1;
	int bed = Q5_U8(Q5_CONFIG + 0x75) == 1 || diagnostics;
	if ((options & OPENQ5_SENSOR_CHECK) && (
			((tools == 1 || tools == 2) && missing_table(Q5_U8(Q5_CONFIG + 5))) ||
			(tools == 2 && missing_table(Q5_U8(Q5_CONFIG + 6))) ||
			(bed && missing_table(Q5_U8(Q5_CONFIG + 7)))))
		return OPENQ5_SETTINGS_SENSOR;
	// Page 30 starts motion and heat without a touch. It can replace
	// the recovery prompt before the main loop polls for the first time.
	if ((options & OPENQ5_NO_AUTO_TEST) && diagnostics)
		return OPENQ5_SETTINGS_DIAGNOSTIC;
#if defined(OPENQ5_COLD_START) || defined(OPENQ5_STOP_GUARD)
	// Both experiments assume one tool and a bed on the two known ADC routes.
	if (Q5_U8(Q5_CONFIG + 4) != 3 || tools != 1 || !bed)
		return OPENQ5_SETTINGS_PROFILE;
	if (Q5_U8(Q5_CONFIG + 5) != 1 || Q5_U8(Q5_CONFIG + 7) != 1)
		return OPENQ5_SETTINGS_SENSOR;
	// X, Y, Z and tool 0 set the direction pin only for 1. Other
	// nonzero values can drive the pin low in both directions.
	for (unsigned i = 0; i < 4; ++i)
		if (Q5_U8(Q5_CONFIG + 0x76 + i) > 1)
			return OPENQ5_SETTINGS_PROFILE;
#endif
#ifdef OPENQ5_CHECK_SAMPLES
	if (!openq5_prepare_sample_limits())
		return OPENQ5_SETTINGS_PROFILE;
#endif
#if defined(OPENQ5_COLD_START) || defined(OPENQ5_SIMULATED_BOARD)
	uint8_t marker = Q5_U8(Q5_MIRROR + 0x44c);
	if (marker == 0xa7 || marker == 0xa8)
		return OPENQ5_SETTINGS_PENDING_JOB;
#endif
	return OPENQ5_SETTINGS_OK;
}

OpenQ5SettingsStatus openq5_read_settings(unsigned options) {
	ConfigFile input;
	q5_clear_bytes(&input, sizeof(input));
	Q5FatVolume *volume = &Q5_PRINT_STATE->volume;
	if (Q5_FAT_VOLUMES[1] != volume && q5_volume_register(1, volume))
		return OPENQ5_SETTINGS_REGISTER;
	unsigned status = q5_file_open(&input.file, "1:/robin_nano_config.txt", Q5_FILE_READ);
#if defined(OPENQ5_COLD_START) || defined(OPENQ5_CHECK_SAMPLES)
	if (status == 4)
		return OPENQ5_SETTINGS_PROFILE;
#endif
	if (status)
		return status == 4 ? check_startup(options) : OPENQ5_SETTINGS_OPEN;
#ifdef OPENQ5_CHECK_SAMPLES
	// A saved drive can pass the profile check after a card change.
	// Require both limits from this file, even if EEPROM has higher ones.
	Q5_F32(Q5_CONFIG + 0x64) = Q5_F32(Q5_CONFIG + 0x68) = 0;
#endif
	Pending changes;
	changes.used = 0;
	OpenQ5SettingsStatus result = read_lines(&input, options, &changes);
	// Leave the file on the card. The test only handles part of the profile.
	if (q5_file_close(&input.file) && result == OPENQ5_SETTINGS_OK)
		return OPENQ5_SETTINGS_CLOSE;
	if (result == OPENQ5_SETTINGS_OK)
		result = check_startup(options);
	if (result == OPENQ5_SETTINGS_OK)
		commit(&changes);
	return result;
}

_Noreturn void openq5_settings_fault(OpenQ5SettingsStatus status) {
	// The serial ports are not initialized at this point. Expose the
	// failure in R0 to the emulator and stop before using a partial file.
	(void)status;
	__builtin_trap();
}
