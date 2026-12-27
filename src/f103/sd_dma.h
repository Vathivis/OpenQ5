#ifndef OPENQ5_SD_DMA_H
#define OPENQ5_SD_DMA_H

#include "sd_sdio.h"

// SDIO uses DMA2 channel 4 on the F103.
typedef struct {
	uint32_t status, clear, reserved[15];
	uint32_t control, count, peripheral, memory;
} Q5SdDma;

_Static_assert(offsetof(Q5SdDma, control) == 0x44, "F103 DMA2 channel 4");

#define Q5_SD_DMA ((volatile Q5SdDma *)0x40020400)
#define Q5_SD_SCRATCH ((uint32_t *)0x20001acc)

enum { Q5_SD_DMA_DONE = 0x2000, Q5_SD_DMA_WAIT = 0x1ffff };

static inline void q5_sd_start_dma(const void *buffer, uint32_t count, unsigned write) {
	Q5_SD_DMA->clear |= 0xf000;
	Q5_SD_DMA->control &= ~1u;
	Q5_SD_DMA->control &= ~0x7ff0u;
	Q5_SD_DMA->control |= write ? 0x10 : 0;
	Q5_SD_DMA->control |= 0;
	Q5_SD_DMA->control |= 0;
	Q5_SD_DMA->control |= 0x80;
	Q5_SD_DMA->control |= 0x200;
	Q5_SD_DMA->control |= 0x800;
	Q5_SD_DMA->control |= 0x3000;
	Q5_SD_DMA->count = count << 7;
	Q5_SD_DMA->peripheral = (uintptr_t)&Q5_SDIO->fifo;
	Q5_SD_DMA->memory = (uintptr_t)buffer;
	Q5_SD_DMA->control |= 1;
}

#endif
