#ifndef OPENQ5_FORMAT_H
#define OPENQ5_FORMAT_H

#include "format_output.h"

int q5_format_fields(Q5FormatWriter writer, void *context, const uint8_t *format, const uint8_t **arguments);
int q5_format(uint8_t *output, const uint8_t *format, ...);

#endif
