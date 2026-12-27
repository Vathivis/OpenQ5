#ifndef OPENQ5_TRANSFER_STATUS_H
#define OPENQ5_TRANSFER_STATUS_H

#include "transfer_buffer.h"

#define Q5_TRANSFER_STATE Q5_U8(Q5_TRANSFER_BASE + 0xb0c)
#define Q5_TRANSFER_IP ((uint8_t *)(Q5_TRANSFER_BASE + 0xb2c))

void q5_transfer_status(const uint8_t *payload, unsigned count);

#endif
