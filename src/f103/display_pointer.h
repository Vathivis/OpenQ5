#ifndef OPENQ5_DISPLAY_POINTER_H
#define OPENQ5_DISPLAY_POINTER_H

#include <stdint.h>

typedef struct {
	int32_t x, y;
	uint8_t pressed, detail[3];
} Q5Pointer;

void q5_touch_calibrate(int x0, int x1, int y0, int y1);
void q5_touch_map(void);
void q5_touch_move(int x, int y);
void q5_touch_position(int x, int y);
void q5_touch_change(const Q5Pointer *point);
void q5_touch_store(const Q5Pointer *point);
int q5_touch_load(Q5Pointer *point);

#endif
