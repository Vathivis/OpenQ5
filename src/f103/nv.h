#ifndef OPENQ5_NV_H
#define OPENQ5_NV_H

#include <stdint.h>

void q5_nv_send_byte(uint8_t value);
uint8_t q5_nv_receive_byte(unsigned acknowledge);
void q5_nv_write(uint16_t offset, const void *data, unsigned count);
void q5_nv_read(uint16_t offset, void *data, unsigned count);

#endif
