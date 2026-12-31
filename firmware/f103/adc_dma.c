// STM32F103, RM0008 sections 11 and 13. ADC1 is the only enabled
// requester on DMA1 channel 1. There is no timer, IRQ or circular reload.
#include "firmware.h"

#define ADC1 0x40012400u
#define ADC_SR REG32(ADC1)
#define ADC_CR1 REG32(ADC1+4)
#define ADC_CR2 REG32(ADC1+8)
#define ADC_SQR1 REG32(ADC1+0x2c)
#define ADC_SQR2 REG32(ADC1+0x30)
#define ADC_SQR3 REG32(ADC1+0x34)
#define ADC_MODE (BIT(0) | (7u << 17) | BIT(20))
#define ADC_SCAN (ADC_MODE | BIT(8))

#define DMA1 0x40020000u
#define STATUS REG32(DMA1)
#define CLEAR REG32(DMA1+4)
#define CHANNEL REG32(DMA1+8)
#define REMAINING REG32(DMA1+12)
#define PERIPHERAL REG32(DMA1+16)
#define MEMORY REG32(DMA1+20)

enum {
	COMPLETE = BIT(1), HALF = BIT(2), ERROR = BIT(3),
	FLAGS = COMPLETE | HALF | ERROR,
	// 16-bit source and destination, increment SRAM only.
	FORMAT = BIT(8) | BIT(10) | BIT(7),
	PAIR = 11 | (10 << 5), SIX = PAIR | (PAIR << 10) | (PAIR << 20)
};

static volatile uint16_t samples[32];

static int transferred(unsigned flags, unsigned remaining) {
	// Bound both waits even if the ADC or DMA clock stops. The outer
	// check still measures the entire acquisition against its deadline.
	for (unsigned i = 0; i < 4096; ++i) {
		unsigned state = STATUS & FLAGS;
		if (state & ERROR)
			return 0;
		if ((state & flags) == flags) {
			if (state != flags || REMAINING != remaining)
				return 0;
			__asm volatile ("dmb" ::: "memory");
			return 1;
		}
	}
	return 0;
}

static void accumulate(Q5DmaSample *out, unsigned start) {
	for (unsigned i = start; i < start+16; ++i) {
		unsigned raw = samples[i];
		if (raw < 4 || raw >= 4092)
			out->rail |= BIT(i & 1);
		out->value[i & 1] += raw >> 2;
	}
}

int q5_adc_dma(DiagReadings *panel, Q5DmaSample *out) {
	// The shortest legal regular sequence for eight tool/bed pairs has
	// all 16 ranks occupied. Run it twice into one normal-mode transfer.
	int ok = 0;
	AHB |= BIT(0);
	(void)AHB;
	CHANNEL = 0;
	if (CHANNEL & BIT(0))
		goto stop;
	CLEAR = FLAGS;
	for (unsigned i = 0; i < 32; ++i)
		samples[i] = 0xffff;  // A missing write cannot reuse an old reading.
	PERIPHERAL = ADC1+0x4c;
	MEMORY = (uintptr_t)samples;
	REMAINING = 32;
	CHANNEL = FORMAT;
	ADC_SR = 0;
	ADC_CR1 = BIT(8);  // SCAN, single sequence per SWSTART
	ADC_SQR3 = SIX;
	ADC_SQR2 = SIX;
	ADC_SQR1 = (15u << 20) | PAIR | (PAIR << 10);
	ADC_CR2 = ADC_SCAN;
	__asm volatile ("dmb" ::: "memory");
	CHANNEL = FORMAT | BIT(0);
	ADC_CR2 = ADC_SCAN | BIT(22);
	if (panel)
		diag_touch(panel);
	if (!transferred(HALF, 16))
		goto stop;
	ADC_CR2 = ADC_SCAN | BIT(22);
	out->rail = out->value[0] = out->value[1] = 0;
	out->first[0] = samples[0];
	out->first[1] = samples[1];
	accumulate(out, 0);
	if (!transferred(HALF | COMPLETE, 0))
		goto stop;
	accumulate(out, 16);
	out->value[0] >>= 2;
	out->value[1] >>= 2;
	ok = 1;

stop:
	// End requests first, then disable the channel before clearing its
	// flags. A failed transfer shuts ADC1 down until recalibration.
	ADC_CR2 = ok ? ADC_MODE : 0;
	CHANNEL = 0;
	if (CHANNEL & BIT(0)) {
		ADC_CR2 = 0;
		ok = 0;
	} else {
		CLEAR = FLAGS;
	}
	ADC_CR1 = 0;
	ADC_SQR1 = ADC_SQR2 = ADC_SQR3 = 0;
	ADC_SR = 0;
	__asm volatile ("dsb" ::: "memory");
	AHB &= ~BIT(0);
	return ok;
}
