#ifndef OPENQ5_THERMAL_CONTROL_H
#define OPENQ5_THERMAL_CONTROL_H

#include <stdint.h>

void q5_manage_heaters(void);
void q5_temperature_reached(uint8_t code, int repeats);

#endif
