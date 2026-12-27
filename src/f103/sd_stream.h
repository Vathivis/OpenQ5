#ifndef OPENQ5_SD_STREAM_H
#define OPENQ5_SD_STREAM_H

#include "sd_file.h"

unsigned q5_file_write(Q5File *file, const void *source, uint32_t count, uint32_t *done);
unsigned q5_file_seek(Q5File *file, uint32_t target);

#endif
