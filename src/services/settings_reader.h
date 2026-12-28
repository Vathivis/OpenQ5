#ifndef OPENQ5_SETTINGS_READER_H
#define OPENQ5_SETTINGS_READER_H

#include <stdint.h>

// The original reader entry is not in the mapped application. The emulator
// can use either the exposed tail alone or additional observed RAM fields.
typedef enum {
	OPENQ5_SETTINGS_OK,
	OPENQ5_SETTINGS_REGISTER,
	OPENQ5_SETTINGS_OPEN,
	OPENQ5_SETTINGS_READ,
	OPENQ5_SETTINGS_LINE,
	OPENQ5_SETTINGS_CLOSE
} OpenQ5SettingsStatus;

OpenQ5SettingsStatus openq5_read_settings(int include_fields);
_Noreturn void openq5_settings_fault(OpenQ5SettingsStatus status);
void openq5_apply_setting(const uint8_t *line);

#endif
