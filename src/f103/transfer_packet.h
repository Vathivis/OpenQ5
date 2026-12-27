#ifndef OPENQ5_TRANSFER_PACKET_H
#define OPENQ5_TRANSFER_PACKET_H

#include <stdint.h>

int q5_transfer_reply(unsigned command, uint32_t *value, uint32_t *length, uint32_t timeout);
void q5_transfer_send(unsigned command, uint32_t value, const uint8_t *payload, unsigned length);
int q5_transfer_begin(uint32_t offset, uint32_t size);

#endif
