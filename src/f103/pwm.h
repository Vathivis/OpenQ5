#ifndef OPENQ5_PWM_H
#define OPENQ5_PWM_H

#include <stdint.h>

typedef struct {
	uint16_t prescaler, direction, period, division;
	uint8_t repetition;
} Q5TimeBase;

typedef struct {
	uint16_t mode, output, inverse_output, pulse;
	uint16_t polarity, inverse_polarity, idle, inverse_idle;
} Q5Compare;

void q5_timer_configure(uintptr_t base, const Q5TimeBase *config);
void q5_timer_compare_1(uintptr_t base, const Q5Compare *config);
void q5_timer_compare_2(uintptr_t base, const Q5Compare *config);
void q5_timer_compare_3(uintptr_t base, const Q5Compare *config);
void q5_timer_compare_4(uintptr_t base, const Q5Compare *config);
void q5_write_pwm(unsigned pin, uint32_t value);

#endif
