#ifndef OPENQ5_PROBE_H
#define OPENQ5_PROBE_H

#include <stdint.h>

void q5_probe_start(int script);
void q5_probe_end(void);
float q5_probe_measure(int first, uint8_t last, uint8_t count, int script);
float q5_probe_result(float x, float y);

#endif
