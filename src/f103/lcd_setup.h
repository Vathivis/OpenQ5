#ifndef OPENQ5_LCD_SETUP_H
#define OPENQ5_LCD_SETUP_H

#include <stdint.h>

typedef struct {
	uint32_t setup, hold, data, turnaround, clock, latency, mode;
} Q5LcdTiming;

typedef struct {
	uint32_t bank, multiplex, type, width, burst, async_wait, polarity;
	uint32_t wrap, wait_active, write, wait, extended, write_burst;
	const Q5LcdTiming *read_timing, *write_timing;
} Q5LcdBusConfig;

void q5_lcd_init(void);
void q5_lcd_fsmc_configure(const Q5LcdBusConfig *config);
void q5_lcd_fsmc_enable(unsigned bank, int enable);
void q5_lcd_delay(unsigned ticks);

#endif
