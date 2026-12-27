#ifndef OPENQ5_THERMAL_ADC_H
#define OPENQ5_THERMAL_ADC_H

#include <stdint.h>

typedef struct {
	uint32_t mode;
	int8_t scan, continuous;
	uint32_t trigger, alignment;
	uint8_t count;
} Q5AdcConfig;

void q5_adc_reset(uintptr_t adc);
void q5_adc_configure(uintptr_t adc, const Q5AdcConfig *config);
void q5_adc_enable(uintptr_t adc, int enable);
void q5_adc_dma_enable(uintptr_t adc, int enable);
void q5_adc_reset_calibration(uintptr_t adc);
int q5_adc_reset_pending(uintptr_t adc);
void q5_adc_calibrate(uintptr_t adc);
int q5_adc_calibration_pending(uintptr_t adc);
void q5_adc_software_start(uintptr_t adc, int enable);
void q5_adc_channel(uintptr_t adc, int channel, int rank, unsigned sample_time);
void q5_init_adc_dma(void);
void q5_init_adc_history(void);

#endif
