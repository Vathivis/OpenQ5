#ifndef OPENQ5_EPR_H
#define OPENQ5_EPR_H

#include <stdint.h>

void q5_report_byte(uint8_t value);
void q5_epr_tool(int offset);
void q5_epr_byte(int offset, const char *label);
void q5_epr_int16(int offset, const char *label);
void q5_epr_int32(int offset, const char *label);
void q5_epr_float(int offset, const char *label, uint8_t precision);

#endif
