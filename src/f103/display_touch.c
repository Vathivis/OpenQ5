#include "display_touch.h"
#include "gpio.h"
#include "interrupts.h"
#include "registers.h"
#include "spi.h"
#ifdef OPENQ5_INSPECTION_PANEL
#include "inspection_panel.h"
#endif

enum {
	SPI2 = 0x40003800, GPIO_A = 0x40010800, SELECT = 0x80,
	LAST_X = 0x2000ce28, LAST_Y = LAST_X + 2, LAST_TICK = LAST_X + 4
};
#define CURRENT ((volatile Q5Touch *)0x2000cdfc)

void q5_touch_rate(uint16_t divider) {
	Q5_U16(SPI2) &= ~0x38;
	Q5_U16(SPI2) |= divider;
	q5_spi_enable(SPI2, 1);
}

uint16_t q5_touch_sample(void) {
	uint16_t sample = q5_spi2_exchange(0) << 8;
	sample |= q5_spi2_exchange(0);
	return sample >> 3 & 0xfff;
}

static uint16_t axis(uint8_t command) {
	q5_gpio_clear(GPIO_A, SELECT);
	q5_spi2_exchange(command);
	uint16_t value = q5_touch_sample();
	q5_gpio_set(GPIO_A, SELECT);
	return value;
}

static int middle(uint16_t values[4]) {
	for (int i = 0; i < 3; ++i) {
		for (int j = i + 1; j < 4; ++j) {
			if (values[i] < values[j]) {
				uint16_t saved = values[i];
				values[i] = values[j];
				values[j] = saved;
			}
		}
	}
	if (values[1] - values[2] > 50)
		return -1;
	return (values[1] + values[2]) / 2;
}

static int released(int x, int y) {
	return x < 11 || y < 11 || x > 4084 || y > 4084;
}

void q5_touch_filter(volatile uint16_t *x, volatile uint16_t *y) {
	uint16_t xs[4], ys[4];
	for (unsigned i = 0; i < 4; ++i) {
		q5_touch_rate(0x28);
		ys[i] = axis(0x90);
		xs[i] = axis(0xd0);
		q5_touch_rate(8);
	}
	int mx = middle(xs);
	if (mx >= 0) {
		*x = mx;
		int my = middle(ys);
		if (my >= 0) {
			*y = my;
#ifdef OPENQ5_INSPECTION_PANEL
			if (released(mx, my))
				openq5_panel_released();
#endif
			return;
		}
	}
#ifdef OPENQ5_INSPECTION_PANEL
	// Rejected groups also produce two zeros. Cancel the gesture
	// before the pointer dispatcher treats those zeros as a release.
	openq5_panel_position(-1, -1);
#endif
	*x = 0;
	*y = 0;
}

static int close_sample(int a, int b) {
	return a - b >= -50 && a - b <= 50;
}

void q5_touch_poll(volatile Q5Touch *touch) {
	uint32_t now = q5_tick_count();
	if (q5_tick_difference(now, Q5_U32(LAST_TICK)) < 21)
		return;
	int old_x = (int16_t)Q5_U16(LAST_X);
	int old_y = (int16_t)Q5_U16(LAST_Y);
	q5_touch_filter((volatile uint16_t *)LAST_X, (volatile uint16_t *)LAST_Y);
	int x = Q5_U16(LAST_X), y = Q5_U16(LAST_Y);
	if (released(x, y)) {
		touch->status = 2;
		return;
	}
	Q5_U32(0x2000cbd4) = 0;
	if (Q5_U8(0x2000cbad) == 1) {
		Q5_U8(0x2000ce88) = 1;
		return;
	}
	if (close_sample(x, old_x) && close_sample(y, old_y)) {
		touch->x = (old_x + x) >> 1;
		touch->y = (old_y + y) >> 1;
		touch->status = 1;
		Q5_U32(LAST_TICK) = now;
	}
}

uint16_t q5_touch_x(void) {
	q5_touch_poll(CURRENT);
	if (CURRENT->status == 2)
		Q5_U32(0x2000cdfc) = 0;
	return CURRENT->x;
}

uint16_t q5_touch_y(void) {
	return CURRENT->y;
}

int q5_touch_status(void) {
	return CURRENT->status;
}

int q5_touch_read(uint16_t *x, uint16_t *y) {
	*x = q5_touch_x();
	*y = q5_touch_y();
	return 1;
}
