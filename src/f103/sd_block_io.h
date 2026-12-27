/* Service boundary below the logical disk interface. */
#ifndef OPENQ5_SD_BLOCK_IO_H
#define OPENQ5_SD_BLOCK_IO_H

#include <stdint.h>

uint32_t q5_sd_init(void);
uint8_t q5_sd_read_blocks(void *buffer, uint32_t sector, uint32_t count);
uint8_t q5_sd_write_blocks(const void *buffer, uint32_t sector, uint32_t count);

#endif
