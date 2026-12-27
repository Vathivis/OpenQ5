#ifndef OPENQ5_SD_DISK_H
#define OPENQ5_SD_DISK_H

#include <stdint.h>

unsigned q5_disk_initialize(unsigned drive);
unsigned q5_disk_status(unsigned drive);
unsigned q5_disk_read(unsigned drive, void *buffer, uint32_t sector, unsigned count);
unsigned q5_disk_write(unsigned drive, const void *buffer, uint32_t sector, unsigned count);
unsigned q5_disk_control(unsigned drive, unsigned command, void *data);

#endif
