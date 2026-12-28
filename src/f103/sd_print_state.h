#ifndef OPENQ5_SD_PRINT_STATE_H
#define OPENQ5_SD_PRINT_STATE_H

#include "sd_file.h"
#include "state.h"

enum {
	Q5_PRINT_ADDRESS = 0x200090e0,
	Q5_PRINT_PATH_BYTES = 100,
	Q5_PRINT_HISTORY = 20,
	Q5_PRINT_ROWS = 5,
	Q5_PRINT_NAME_BYTES = 200,
	OPENQ5_DISCARD_UPLOAD = 2
};

// These fields share one contiguous RAM range. Both the browser and
// M23 clear the same path. The position history begins after the rows.
typedef struct {
	Q5File file;
	Q5FatVolume volume;
	uint32_t size;
	volatile uint32_t position;
	uint8_t reserved[8];
	volatile uint8_t active, mounted, recording;
	uint8_t unknown[0x494 - 0x46f];
	volatile uint32_t browser_cursor, browser_count;
	char path[Q5_PRINT_PATH_BYTES];
	uint8_t names[Q5_PRINT_ROWS][Q5_PRINT_NAME_BYTES];
	uint8_t types[Q5_PRINT_ROWS];
	volatile uint8_t rows, scan_status;
	uint32_t history[Q5_PRINT_HISTORY];
	volatile uintptr_t next_position;
} Q5PrintState;

// The marker precedes seven unaligned 32-bit values in the saved record.
typedef struct __attribute__((packed)) {
	uint8_t marker;
	uint32_t position[3], command[4];
	int16_t rate;
	uint8_t bed;
	int16_t target[2];
	uint32_t file_offset;
	uint8_t path[32], output;
} Q5ResumeRecord;

_Static_assert(offsetof(Q5PrintState, size) == 0x45c, "F103 print size");
_Static_assert(offsetof(Q5PrintState, active) == 0x46c, "F103 print state");
_Static_assert(offsetof(Q5PrintState, recording) == 0x46e, "F103 command recording");
_Static_assert(offsetof(Q5PrintState, browser_cursor) == 0x494, "F103 directory cursor");
_Static_assert(offsetof(Q5PrintState, path) == 0x49c, "F103 shared path");
_Static_assert(offsetof(Q5PrintState, names) == 0x500, "F103 directory rows");
_Static_assert(offsetof(Q5PrintState, scan_status) == 0x8ee, "F103 scan result");
_Static_assert(offsetof(Q5PrintState, history) == 0x8f0, "F103 command history");
_Static_assert(offsetof(Q5PrintState, next_position) == 0x940, "F103 history cursor");
// Keep the status byte separate. Including it in the struct would make
// the LCD identifier occupy the last two bytes of alignment padding.
_Static_assert(Q5_PRINT_ADDRESS + sizeof(Q5PrintState) == Q5_JOB_STATUS, "F103 job status");
_Static_assert(Q5_LCD_IDENTIFIER + 2 == Q5_MIRROR, "F103 LCD identifier");
_Static_assert(offsetof(Q5ResumeRecord, file_offset) == 0x24, "F103 saved offset");
_Static_assert(offsetof(Q5ResumeRecord, output) == 0x48, "F103 saved output");

#define Q5_PRINT_STATE ((Q5PrintState *)Q5_PRINT_ADDRESS)
#define Q5_RESUME_RECORD ((const volatile Q5ResumeRecord *)(Q5_MIRROR + 0x44c))
#define Q5_RESUME_AXIS(i) Q5_U32(0x200020ec + (i)*4)
#define Q5_RESUME_SCAN 0xa8

static inline int q5_recording_line(uint8_t from_script) {
	unsigned recording = Q5_PRINT_STATE->recording;
#ifdef OPENQ5_REJECT_UPLOADS
	// A refused serial upload can overlap a running job. Let that
	// job's own input continue to the dispatcher, even a file M29.
	if (recording == OPENQ5_DISCARD_UPLOAD && from_script)
		return 0;
#else
	(void)from_script;
#endif
	return recording != 0;
}

#endif
