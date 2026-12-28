#ifndef OPENQ5_SD_SPI_SETUP_H
#define OPENQ5_SD_SPI_SETUP_H

#include <stdint.h>

void q5_spi_init(void);
void q5_spi_erase_request(uint32_t address);
void q5_spi_write(const void *src, uint32_t address, uint32_t count);

#endif
