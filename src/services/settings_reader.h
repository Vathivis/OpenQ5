#ifndef OPENQ5_SETTINGS_READER_H
#define OPENQ5_SETTINGS_READER_H

#include <stdint.h>

// The original reader entry is not in the mapped application. The emulator
// can use either the exposed tail alone or additional observed RAM fields.
int openq5_read_settings(int include_fields);
void openq5_apply_setting(const uint8_t *line);

#endif
