#include "thermal_adc.h"
#include "clocks.h"
#include "dma.h"
#include "gpio.h"
#include "state.h"

enum {
	ADC1 = 0x40012400, ADC2 = 0x40012800, ADC3 = 0x40013c00,
	CONTROL1 = 4, CONTROL2 = 8, SAMPLE1 = 12, SAMPLE2 = 16,
	SEQUENCE1 = 0x2c, SEQUENCE2 = 0x30, SEQUENCE3 = 0x34, DATA = 0x4c
};

void q5_adc_reset(uintptr_t adc) {
	uint32_t mask;
	switch (adc) {
	case ADC1: mask = 0x200; break;
	case ADC2: mask = 0x400; break;
	case ADC3: mask = 0x8000; break;
	default: return;
	}
	// The stock call is to 0x2a828, which accesses 0x4002100c.
	q5_apb2_reset(mask, 1);
	q5_apb2_reset(mask, 0);
}

void q5_adc_configure(uintptr_t adc, const Q5AdcConfig *config) {
	uint32_t word = Q5_U32(adc + CONTROL1) & 0xfff0feff;
	Q5_U32(adc + CONTROL1) = word | config->mode | ((uint32_t)config->scan << 8);
	word = Q5_U32(adc + CONTROL2) & 0xfff1f7fd;
	Q5_U32(adc + CONTROL2) = word | config->alignment | config->trigger | ((uint32_t)config->continuous << 1);
	word = Q5_U32(adc + SEQUENCE1) & ~0xf00000u;
	Q5_U32(adc + SEQUENCE1) = word | ((uint32_t)(uint8_t)(config->count - 1) << 20);
}

static void control(uintptr_t adc, uint32_t mask, int enable) {
	uint32_t word = Q5_U32(adc + CONTROL2);
	Q5_U32(adc + CONTROL2) = enable ? word | mask : word & ~mask;
}

void q5_adc_enable(uintptr_t adc, int enable) {
	control(adc, 1, enable);
}

void q5_adc_dma_enable(uintptr_t adc, int enable) {
	control(adc, 0x100, enable);
}

void q5_adc_reset_calibration(uintptr_t adc) {
	control(adc, 8, 1);
}

int q5_adc_reset_pending(uintptr_t adc) {
	return (Q5_U32(adc + CONTROL2) >> 3) & 1;
}

void q5_adc_calibrate(uintptr_t adc) {
	control(adc, 4, 1);
}

int q5_adc_calibration_pending(uintptr_t adc) {
	return (Q5_U32(adc + CONTROL2) >> 2) & 1;
}

void q5_adc_software_start(uintptr_t adc, int enable) {
	control(adc, 0x500000, enable);
}

// ARM register shifts use the low byte. Shifts of 32 or more give zero.
static void field(uintptr_t reg, uint32_t value, uint32_t mask, uint8_t shift) {
	uint32_t word = Q5_U32(reg);
	if (shift < 32)
		word = (word & ~(mask << shift)) | (value << shift);
	Q5_U32(reg) = word;
}

// 0x4d9ee. Channels are zero-based. Sequence positions start at one.
void q5_adc_channel(uintptr_t adc, int channel, int rank, unsigned sample_time) {
	if (channel < 10)
		field(adc + SAMPLE2, sample_time, 7, 3u*channel);
	else
		field(adc + SAMPLE1, sample_time, 7, 3u*(channel-10));
	if (rank < 7)
		field(adc + SEQUENCE3, channel, 31, 5u*(rank-1u));
	else if (rank < 13)
		field(adc + SEQUENCE2, channel, 31, 5u*(rank-7));
	else
		field(adc + SEQUENCE1, channel, 31, 5u*(rank-13));
}

// 0x2a56c. DMA1 channel 1 captures four halfwords in circular mode.
void q5_init_adc_dma(void) {
	static const Q5DmaConfig dma = {
		.peripheral = ADC1 + DATA, .memory = 0x2000ce30, .count = 4,
		.memory_increment = 0x80, .peripheral_size = 0x100, .memory_size = 0x400, .mode = 0x20
	};
	static const Q5GpioConfig inputs = {.pins = 3, .mode = 0};
	static const Q5AdcConfig scan = {.scan = 1, .continuous = 1, .trigger = 0xe0000, .count = 4};

	q5_ahb_clock(1, 1);
	q5_dma_reset(Q5_DMA1 + 8);
	q5_dma_configure(Q5_DMA1 + 8, &dma);
	q5_dma_enable(Q5_DMA1 + 8, 1);
	q5_apb2_clock(0x210, 1);
	q5_adc_clock_divider(0x8000);
	q5_gpio_configure(0x40011000, &inputs);
	q5_adc_reset(ADC1);
	q5_adc_configure(ADC1, &scan);
	q5_adc_channel(ADC1, 11, 1, 5);
	q5_adc_channel(ADC1, 12, 2, 5);
	q5_adc_channel(ADC1, 10, 3, 5);
	q5_adc_channel(ADC1, 13, 4, 5);
	q5_adc_dma_enable(ADC1, 1);
	q5_adc_enable(ADC1, 1);
	q5_adc_reset_calibration(ADC1);
	while (q5_adc_reset_pending(ADC1)) {}
	q5_adc_calibrate(ADC1);
	while (q5_adc_calibration_pending(ADC1)) {}
	q5_adc_software_start(ADC1, 1);
}

// 0x0efe4. Preserve the existing pin mask. Each history has ten entries.
void q5_init_adc_history(void) {
	q5_init_adc_dma();
	uint32_t mask = Q5_U32(0x2000b958);
	for (unsigned i = 0; i < Q5_U8(Q5_DERIVED + 0x14); ++i) {
		Q5_U16(0x2000cd84 + 2*i) = 0;
		unsigned pin = Q5_U8(0x2000cdcc + i);
		Q5_U32(0x2000b934 + 4*i) = 20480;
		if (pin < 32)
			mask |= 1u << pin;
		for (unsigned j = 0; j < 10; ++j)
			Q5_U32(0x2000b7cc + 40*i + 4*j) = 2048;
	}
	Q5_U32(0x2000b958) = mask;
}
