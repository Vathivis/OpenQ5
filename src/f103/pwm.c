#include "pwm.h"
#include "clocks.h"
#include "gpio.h"
#include "registers.h"
#include "timers.h"

enum {
	TIM1 = 0x40012c00, TIM2 = 0x40000000, TIM3 = 0x40000400, TIM4 = 0x40000800,
	TIM5 = 0x40000c00, TIM6 = 0x40001000, TIM7 = 0x40001400, TIM8 = 0x40013400,
	TIM15 = 0x40014000, TIM16 = 0x40014400, TIM17 = 0x40014800
};

static int repetition(uintptr_t base) {
	return base == TIM1 || base == TIM8 || base == TIM15 || base == TIM16 || base == TIM17;
}

void q5_timer_configure(uintptr_t base, const Q5TimeBase *config) {
	uint16_t control = Q5_U16(base);
	if (base == TIM1 || base == TIM2 || base == TIM3 || base == TIM4 || base == TIM5 || base == TIM8)
		control = (control & ~0x70) | config->direction;
	if (base != TIM6 && base != TIM7)
		control = (control & ~0x300) | config->division;
	Q5_U16(base) = control;
	Q5_U16(base + 0x2c) = config->period;
	Q5_U16(base + 0x28) = config->prescaler;
	if (repetition(base))
		Q5_U16(base + 0x30) = config->repetition;
	Q5_U16(base + 0x14) = 1;
}

// Disable the selected channel before reading the other settings. Keep the
// register order of the four original output compare functions.
static void compare(uintptr_t base, const Q5Compare *config, unsigned channel) {
	unsigned shift = 4 * channel;
	uintptr_t mode_register = base + (channel < 2 ? 0x18 : 0x1c);
	unsigned mode_shift = 8 * (channel & 1);
	Q5_U16(base + 0x20) &= ~(1u << shift);
	uint16_t enable = Q5_U16(base + 0x20);
	uint16_t control = Q5_U16(base + 4);
	uint16_t mode = Q5_U16(mode_register);
	mode = (mode & ~(0x73u << mode_shift)) | ((uint32_t)config->mode << mode_shift);
	enable = (enable & ~(2u << shift)) | ((uint32_t)(config->polarity | config->output) << shift);

	if (base == TIM1 || base == TIM8 || (channel == 0 && repetition(base))) {
		if (channel < 3) {
			enable = (enable & ~(8u << shift)) | ((uint32_t)config->inverse_polarity << shift);
			enable = (enable & ~(4u << shift)) | ((uint32_t)config->inverse_output << shift);
			control = (control & ~(0x300u << (channel*2))) |
				((uint32_t)(config->idle | config->inverse_idle) << (channel*2));
		} else {
			control = (control & ~0x4000u) | ((uint32_t)config->idle << 6);
		}
	}
	Q5_U16(base + 4) = control;
	Q5_U16(mode_register) = mode;
	Q5_U16(base + 0x34 + shift) = config->pulse;
	Q5_U16(base + 0x20) = enable;
}

void q5_timer_compare_1(uintptr_t base, const Q5Compare *config) {
	compare(base, config, 0);
}

void q5_timer_compare_2(uintptr_t base, const Q5Compare *config) {
	compare(base, config, 1);
}

void q5_timer_compare_3(uintptr_t base, const Q5Compare *config) {
	compare(base, config, 2);
}

void q5_timer_compare_4(uintptr_t base, const Q5Compare *config) {
	compare(base, config, 3);
}

#define PWM_BITS Q5_U32(0x200026dc)
#define PWM_READY(pin) Q5_U8(0x200026e0 + (pin))
#define CORE_CLOCK Q5_U32(0x20002854)

typedef struct {
	uintptr_t timer;
	uint8_t channel;
} PwmPin;

// Only these pins have timer channels. All other connected pins use a threshold.
static const PwmPin outputs[89] = {
	[0] = {TIM1, 3}, [1] = {TIM1, 2}, [22] = {TIM1, 1},
	[4] = {TIM4, 1}, [5] = {TIM4, 2}, [6] = {TIM4, 3}, [7] = {TIM4, 4},
	[8] = {TIM8, 1}, [9] = {TIM8, 2}, [10] = {TIM8, 3}, [11] = {TIM8, 4},
	[52] = {TIM3, 2}, [53] = {TIM3, 1}, [64] = {TIM3, 3}, [65] = {TIM3, 4},
	[58] = {TIM5, 1}, [59] = {TIM2, 2}, [60] = {TIM2, 3}, [61] = {TIM2, 4}
};

static uint32_t to_byte_scale(uint32_t value) {
	unsigned bits = PWM_BITS;
	if (bits <= 8)
		return value << (8 - bits);
	unsigned shift = (bits - 8) & 255;
	return shift < 32 ? value >> shift : 0;
}

static void start_timer(uintptr_t base, uint16_t prescaler) {
	q5_apb2_clock(1, 1);
	if (base == TIM1 || base == TIM8)
		q5_apb2_clock(base == TIM1 ? 0x800 : 0x2000, 1);
	else
		q5_apb1_clock(1u << ((base - TIM2) / 0x400), 1);
	const Q5TimeBase time = {.prescaler = prescaler, .period = 999};
	q5_timer_configure(base, &time);
}

// 0x3827c. Stock first rounds down to a whole percent. A value of 255
// therefore produces a pulse of 1000 against a period register of 999.
void q5_write_pwm(unsigned pin, uint32_t value) {
	if (pin >= sizeof(outputs) / sizeof(*outputs))
		return;
	uintptr_t base = outputs[pin].timer;
	if (!base) {
		q5_output_mode(pin, 1);
		q5_write_output(pin, to_byte_scale(value) >= 128);
		return;
	}
	uint32_t scaled = to_byte_scale(value);
	uint16_t divider = CORE_CLOCK / 1000000u - 1;
	uint16_t percent = scaled * 100u / 255u;
	q5_output_mode(pin, 4);
	if (!PWM_READY(pin)) {
		start_timer(base, divider);
		PWM_READY(pin) = 1;
	}
	const Q5Compare config = {
		.mode = 0x60, .output = 1, .pulse = percent * 10u, .inverse_polarity = 8
	};
	switch (outputs[pin].channel) {
	case 1:
		q5_timer_compare_1(base, &config);
		q5_timer_preload_1(base, 8);
		break;
	case 2:
		q5_timer_compare_2(base, &config);
		q5_timer_preload_2(base, 8);
		break;
	case 3:
		q5_timer_compare_3(base, &config);
		q5_timer_preload_3(base, 8);
		break;
	case 4:
		q5_timer_compare_4(base, &config);
		q5_timer_preload_4(base, 8);
		break;
	}
	q5_timer_period_preload(base, 1);
	q5_timer_enable(base, 1);
	q5_timer_main_output(base, 1);
}
