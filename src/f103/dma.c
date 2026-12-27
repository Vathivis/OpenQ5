/* F103 DMA controllers and channel registers. */
#include "dma.h"
#include "registers.h"

// 0x42c28. The first controller has seven channels. The second has five.
void q5_dma_reset(uintptr_t channel) {
	Q5_U32(channel) &= 0xfffe;
	for (unsigned i = 0; i < 4; ++i)
		Q5_U32(channel + 4*i) = 0;
	uintptr_t base = channel < Q5_DMA2 ? Q5_DMA1 : Q5_DMA2;
	unsigned count = base == Q5_DMA1 ? 7 : 5;
	for (unsigned i = 0; i < count; ++i) {
		if (channel == base + 8 + 20*i) {
			Q5_U32(base + 4) |= 15u << (4*i);
			return;
		}
	}
}

// 0x42d18
void q5_dma_configure(uintptr_t channel, const Q5DmaConfig *config) {
	uint32_t flags = config->direction | config->mode | config->peripheral_increment |
		config->memory_increment | config->peripheral_size | config->memory_size |
		config->priority | config->memory_to_memory;
	Q5_U32(channel) = (Q5_U32(channel) & ~0x7ff0u) | flags;
	Q5_U32(channel + 4) = config->count;
	Q5_U32(channel + 8) = config->peripheral;
	Q5_U32(channel + 12) = config->memory;
}

// 0x42d4e
void q5_dma_enable(uintptr_t channel, int enable) {
	uint32_t word = Q5_U32(channel);
	Q5_U32(channel) = enable ? word | 1 : word & 0xfffe;
}

// 0x42d62
void q5_dma_interrupts(uintptr_t channel, uint32_t mask, int enable) {
	uint32_t word = Q5_U32(channel);
	Q5_U32(channel) = enable ? word | mask : word & ~mask;
}

// 0x42d72
int q5_dma_flag(uint32_t mask) {
	uintptr_t status = mask & (1u << 28) ? Q5_DMA2 : Q5_DMA1;
	return (Q5_U32(status) & mask) != 0;
}
