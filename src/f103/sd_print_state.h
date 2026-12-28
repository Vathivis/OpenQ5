#ifndef OPENQ5_SD_PRINT_STATE_H
#define OPENQ5_SD_PRINT_STATE_H

#include "sd_file.h"
#include "state.h"

typedef struct {
	Q5File file;
	Q5FatVolume volume;
	uint32_t size;
	volatile uint32_t position;
	uint8_t reserved[8];
	volatile uint8_t active, mounted, recording;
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
_Static_assert(offsetof(Q5ResumeRecord, file_offset) == 0x24, "F103 saved offset");
_Static_assert(offsetof(Q5ResumeRecord, output) == 0x48, "F103 saved output");

#define Q5_PRINT_STATE ((Q5PrintState *)0x200090e0)
#define Q5_RESUME_RECORD ((const volatile Q5ResumeRecord *)(Q5_MIRROR + 0x44c))
#define Q5_RESUME_AXIS(i) Q5_U32(0x200020ec + (i)*4)
#define Q5_RESUME_SCAN 0xa8

#endif
