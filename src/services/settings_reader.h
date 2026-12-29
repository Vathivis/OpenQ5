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
	OPENQ5_SETTINGS_CLOSE,
	OPENQ5_SETTINGS_CAPACITY,
	OPENQ5_SETTINGS_SENSOR,
	OPENQ5_SETTINGS_DIAGNOSTIC,
	OPENQ5_SETTINGS_PROFILE,
	OPENQ5_SETTINGS_PENDING_JOB
} OpenQ5SettingsStatus;

enum {
	OPENQ5_SCALARS = 1,
	OPENQ5_STAGE_WRITES = 2,
	OPENQ5_DISPLAY_FIELDS = 4,
	OPENQ5_SENSOR_CHECK = 8,
	OPENQ5_NO_AUTO_TEST = 16
};

OpenQ5SettingsStatus openq5_read_settings(unsigned options);
_Noreturn void openq5_settings_fault(OpenQ5SettingsStatus status);
void openq5_apply_setting(const uint8_t *line);
void openq5_apply_display_setting(const uint8_t *line);

#endif
