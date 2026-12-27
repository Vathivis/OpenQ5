#ifndef OPENQ5_DMA_H
#define OPENQ5_DMA_H

#include <stdint.h>

enum { Q5_DMA1 = 0x40020000, Q5_DMA2 = 0x40020400 };

typedef struct {
	uint32_t peripheral, memory, direction, count;
	uint32_t peripheral_increment, memory_increment, peripheral_size, memory_size;
	uint32_t mode, priority, memory_to_memory;
} Q5DmaConfig;

void q5_dma_reset(uintptr_t channel);
void q5_dma_configure(uintptr_t channel, const Q5DmaConfig *config);
void q5_dma_enable(uintptr_t channel, int enable);
void q5_dma_interrupts(uintptr_t channel, uint32_t mask, int enable);
int q5_dma_flag(uint32_t mask);

#endif
