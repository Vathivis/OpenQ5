#ifndef OPENQ5_DISPLAY_QR_DATA_H
#define OPENQ5_DISPLAY_QR_DATA_H

#include "display_qr_grid.h"

enum { Q5_QR_DATA = Q5_QR + 0x2d8, Q5_QR_SEGMENTS = Q5_QR + 0x468 };

int q5_qr_payload(const uint8_t *text, int length, unsigned group);

#endif
