#ifndef OPENQ5_DISPLAY_QR_GRID_H
#define OPENQ5_DISPLAY_QR_GRID_H

#include "registers.h"

enum {
	Q5_QR = 0x20000d08, Q5_QR_STRIDE = 21,
	Q5_QR_SIZE = Q5_QR + 0x2d0, Q5_QR_BITS = Q5_QR + 0x2d4,
	Q5_QR_COUNT = Q5_QR + 0x46c, Q5_QR_BYTES = Q5_QR + 0x470,
	Q5_QR_LEVEL = Q5_QR + 0x600, Q5_QR_VERSION = Q5_QR + 0x604, Q5_QR_MASK = Q5_QR + 0x608
};
#define Q5_QR_CELL(x, y) Q5_U8(Q5_QR + Q5_QR_STRIDE * (x) + (y))

void q5_move_bytes(void *dest, const void *src, unsigned count);
void q5_qr_place(void);
void q5_qr_mask(unsigned mask);
void q5_qr_format(unsigned mask);
int q5_qr_penalty(void);
void q5_qr_patterns(void);

#endif
