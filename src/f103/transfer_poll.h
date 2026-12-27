#ifndef OPENQ5_TRANSFER_POLL_H
#define OPENQ5_TRANSFER_POLL_H

#include <stdint.h>

void q5_dma_clear(uint32_t mask);
void q5_transfer_dma_irq(void);
void q5_transfer_poll(void);

#endif
