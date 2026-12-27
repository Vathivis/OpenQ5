#ifndef OPENQ5_DISPLAY_TOUCH_H
#define OPENQ5_DISPLAY_TOUCH_H

#include <stdint.h>

typedef struct {
	uint16_t x, y;
	int8_t status;
} Q5Touch;

void q5_touch_rate(uint16_t divider);
uint16_t q5_touch_sample(void);
void q5_touch_filter(volatile uint16_t *x, volatile uint16_t *y);
void q5_touch_poll(volatile Q5Touch *touch);
uint16_t q5_touch_x(void);
uint16_t q5_touch_y(void);
int q5_touch_status(void);
int q5_touch_read(uint16_t *x, uint16_t *y);

#endif
