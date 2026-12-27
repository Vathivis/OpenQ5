#ifndef OPENQ5_SD_CONVERSION_TAIL_H
#define OPENQ5_SD_CONVERSION_TAIL_H

#include <stdint.h>

// Interior register contracts only. The last argument represents APSR.Z.
float q5_uint_float_tail(uint32_t value, unsigned zero);
double q5_uint_double_tail(uint32_t value, uint32_t high, unsigned zero);

#endif
