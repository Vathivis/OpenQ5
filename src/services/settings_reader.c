// OpenQ5 framing for the known Q5 settings tail and optional RAM mappings.
#include "settings_reader.h"
#include "runtime.h"
#include "sd_config_tail.h"
#include "sd_open.h"
#include "sd_print_state.h"

enum { LINE_BYTES = 1024, MAX_INPUT = 740 };

static OpenQ5SettingsStatus read_lines(ConfigFile *input, int include_fields) {
	// Keep the same padded input as the stock fragment tests. The parser
	// can scan past a delimiter for the second member of a coordinate.
	uint8_t block[128], line[LINE_BYTES];
	unsigned used = 0;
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
		for (unsigned i = 0; i < count; ++i) {
			uint8_t byte = block[i];
			if (!byte || used == MAX_INPUT)
				return OPENQ5_SETTINGS_LINE;
			line[used++] = byte;
			if (byte == '\n') {
				q5_clear_bytes(line + used, sizeof(line) - used);
				if (include_fields)
					openq5_apply_setting(line);
				// The screen byte is an exit value in the known code. Its
				// destination lies outside that code, so do not apply it.
				(void)openq5_config_line_tail(input, line, 0);
				used = 0;
			}
		}
		if (eof)
			return OPENQ5_SETTINGS_OK;
	}
}

OpenQ5SettingsStatus openq5_read_settings(int include_fields) {
	ConfigFile input;
	q5_clear_bytes(&input, sizeof(input));
	Q5FatVolume *volume = &Q5_PRINT_STATE->volume;
	if (Q5_FAT_VOLUMES[1] != volume && q5_volume_register(1, volume))
		return OPENQ5_SETTINGS_REGISTER;
	unsigned status = q5_file_open(&input.file, "1:/robin_nano_config.txt", Q5_FILE_READ);
	if (status)
		return status == 4 ? OPENQ5_SETTINGS_OK : OPENQ5_SETTINGS_OPEN;
	OpenQ5SettingsStatus result = read_lines(&input, include_fields);
	// Leave the file on the card. The test only handles part of the profile.
	if (q5_file_close(&input.file) && result == OPENQ5_SETTINGS_OK)
		return OPENQ5_SETTINGS_CLOSE;
	return result;
}

_Noreturn void openq5_settings_fault(OpenQ5SettingsStatus status) {
	// The serial ports are not initialized at this point. Expose the
	// failure in R0 to the emulator and stop before using a partial file.
	(void)status;
	__builtin_trap();
}
