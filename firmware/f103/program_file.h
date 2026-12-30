#ifndef OPENQ5_NATIVE_PROGRAM_FILE_H
#define OPENQ5_NATIVE_PROGRAM_FILE_H

#include "executor.h"
#include "../../src/f103/sd_file.h"

enum Q5FileMode { Q5_STREAM_ERROR, Q5_STREAM_CHAIN, Q5_STREAM_READ, Q5_STREAM_WAIT, Q5_STREAM_END };

typedef struct {
	uint32_t consumed, check, left;
	unsigned offset, length;
	Q5File file;
	uint8_t block[128];
#if OPENQ5_REVISION >= 9
	uint32_t line, first_byte;
	uint16_t code;
	char group;
	uint8_t previous;
#endif
} Q5Stream;

// Supply an entry from the current validated FAT32 directory. Read one
// FAT link or at most 128 input bytes per call. No write operation.
int q5_stream_open(Q5Stream *s, Q5FatVolume *v, uint32_t first, uint32_t size);
enum Q5FileMode q5_stream_pump(Q5Stream *s, Q5Executor *x, unsigned now);

#endif
