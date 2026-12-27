#ifndef OPENQ5_CLOCKS_H
#define OPENQ5_CLOCKS_H

#include <stdint.h>

typedef struct {
	uint32_t system, ahb, apb1, apb2, adc;
} Q5Clocks;

void q5_adc_clock_divider(uint32_t selection);
void q5_read_clocks(Q5Clocks *rates);
void q5_ahb_clock(uint32_t mask, int enable);
void q5_apb2_clock(uint32_t mask, int enable);
void q5_apb1_clock(uint32_t mask, int enable);
void q5_apb2_reset(uint32_t mask, int active);

#endif
