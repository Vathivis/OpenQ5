#ifndef OPENQ5_THERMAL_TUNE_H
#define OPENQ5_THERMAL_TUNE_H

#include <stdint.h>

void q5_pid_autotune(uintptr_t heater, float target, uint8_t channel, int cycles, int save);

#endif
