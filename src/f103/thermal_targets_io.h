#ifndef OPENQ5_THERMAL_TARGETS_IO_H
#define OPENQ5_THERMAL_TARGETS_IO_H

#include <stdint.h>

void q5_periodic_service(void);
void q5_probe_move(int32_t x, int32_t y, int32_t z, int32_t e, float feed, int wait, int check, int optimize);

#endif
