#ifndef OPENQ5_THERMAL_TARGETS_H
#define OPENQ5_THERMAL_TARGETS_H

#include <stdint.h>

void q5_wait_heater(uintptr_t heater);
void q5_wait_hotends(void);
void q5_set_hotend_target(float target, uint8_t tool, int watch, int wait);
void q5_set_bed_target(float target, int watch);

#endif
