// Test provider for the visible end of the Q5 configuration parser.
// Framing is an OpenQ5 input. The original file reader is unavailable.
#include "boundaries.h"
#include "runtime.h"
#include "sd_config_tail.h"
#include "sd_open.h"
#include "sd_print_state.h"

enum { LINE_BYTES = 1024, MAX_INPUT = 740 };

static int read_lines(ConfigFile *input) {
	// Keep the same padded input as the stock fragment tests. The parser
	// can scan past a delimiter for the second member of a coordinate.
	uint8_t block[128], line[LINE_BYTES];
	unsigned used = 0;
	for (;;) {
		uint32_t count;
		if (q5_file_read(&input->file, block, sizeof(block), &count))
			return 0;
		int eof = !count;
		if (eof) {
			if (!used)
				return 1;
			// Complete the last line even when it has no final LF.
			block[count++] = '\n';
		}
		for (unsigned i = 0; i < count; ++i) {
			uint8_t byte = block[i];
			if (!byte || used == MAX_INPUT)
				return 0;
			line[used++] = byte;
			if (byte == '\n') {
				q5_clear_bytes(line + used, sizeof(line) - used);
				// The screen byte is an exit value in the known code. Its
				// destination lies outside that code, so do not apply it.
				(void)openq5_config_line_tail(input, line, 0);
				used = 0;
			}
		}
		if (eof)
			return 1;
	}
}

int openq5_resume(OpenQ5Boundary site, void *state) {
	// These three acknowledgements allow the reset test to reach the
	// serial loop. The other services are outside this fixture.
	if (site == OPENQ5_CONSTRUCTOR)
		return state == 0;
	if (state != Q5_PRINT_STATE)
		return 0;
	if (site != OPENQ5_CONFIG_FILE)
		return site == OPENQ5_PRINT_SETUP || site == OPENQ5_PRINT_POLL;
	ConfigFile input;
	q5_clear_bytes(&input, sizeof(input));
	Q5FatVolume *volume = &Q5_PRINT_STATE->volume;
	if (Q5_FAT_VOLUMES[1] != volume && q5_volume_register(1, volume))
		return 0;
	unsigned status = q5_file_open(&input.file, "1:/robin_nano_config.txt", Q5_FILE_READ);
	if (status)
		return status == 4; // No file. Retain the supplied defaults.
	int ok = read_lines(&input);
	// Leave the file on the card. The test only handles part of the profile.
	return !q5_file_close(&input.file) && ok;
}
