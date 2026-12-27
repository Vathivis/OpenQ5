#ifndef OPENQ5_THERMAL_CHANNELS_H
#define OPENQ5_THERMAL_CHANNELS_H

#include <stdint.h>

void q5_assign_adc_channels(void);
void q5_init_heater_channels(void);
float q5_bed_temperature(void);
void q5_clear_heater_errors(void);
void q5_heater_integral_limits(uintptr_t heater);

#endif
