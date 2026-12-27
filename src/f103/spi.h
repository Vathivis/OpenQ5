#ifndef OPENQ5_SPI_H
#define OPENQ5_SPI_H

#include <stdint.h>
#include "sd_name_io.h"

typedef struct {
	uint16_t direction, mode, size, polarity, phase, select, prescaler, first_bit, polynomial;
} Q5SpiConfig;

void q5_spi_configure(uintptr_t spi, const Q5SpiConfig *config);
void q5_spi_enable(uintptr_t spi, int enable);
void q5_spi_dma_request(uintptr_t spi, uint16_t mask, int enable);
void q5_spi_send(uintptr_t spi, uint16_t word);
uint16_t q5_spi_receive(uintptr_t spi);
int q5_spi_flag(uintptr_t spi, uint16_t mask);
uint8_t q5_spi2_exchange(uint8_t byte);
void q5_spi_dma_mode(unsigned mode);

#endif
