#ifndef OPENQ5_SD_CONFIG_TAIL_H
#define OPENQ5_SD_CONFIG_TAIL_H

#include "sd_file.h"

// Only the end of the line parser is present. R4 addresses a file followed by
// its value buffer. R5, R6 and R7 are modeled as the mirror, config and UI.
// Each isolated block has its own inputs. No caller before 0x8004 is assumed.
typedef struct {
	Q5File file;
	char value[201];
	const char *source_name;
	const char *saved_name;
} ConfigFile;

_Static_assert(offsetof(ConfigFile, value) == 0x228, "Config value");
_Static_assert(offsetof(ConfigFile, source_name) == 0x2f4, "Config source");
_Static_assert(offsetof(ConfigFile, saved_name) == 0x2f8, "Config destination");

// These are entry points into recovered fragments. The original framing,
// initial counter and source and destination names remain explicit inputs.
void openq5_config_address_tail(ConfigFile *f, const uint8_t *line, const uint8_t *key, unsigned used);
int openq5_config_line_tail(ConfigFile *f, const uint8_t *line, unsigned used);
unsigned openq5_config_finish_file(ConfigFile *f);

// Internal adapters. The comparison entry writes immediately. The file
// service can collect the same requests until a successful close.
typedef enum {
	CONFIG_BYTE, CONFIG_INT, CONFIG_FLOAT, CONFIG_TEXT
} ConfigStorage;
typedef void (*ConfigWrite)(void *context, ConfigStorage kind, uint16_t cell,
		const void *value, unsigned count);
typedef struct {
	ConfigWrite write;
	void *context;
} ConfigWriter;

int openq5_config_line_to(ConfigFile *f, const uint8_t *line, unsigned used, ConfigWriter out);
void openq5_config_save(void *context, ConfigStorage kind, uint16_t cell,
		const void *value, unsigned count);

#endif
