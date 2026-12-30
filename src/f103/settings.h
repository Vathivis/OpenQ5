#ifndef OPENQ5_SETTINGS_H
#define OPENQ5_SETTINGS_H

#include <stdint.h>

enum {
	Q5_SETTINGS_BYTES = 0x44c,
	Q5_CHECKSUM_OFFSET = 0x68,
	Q5_MESH_OFFSET = 0x546,
	Q5_MESH_CELLS = 25
};

static inline uint8_t q5_settings_sum(const volatile uint8_t *bytes) {
	uint8_t sum = 0;
	for (unsigned i = 0; i < Q5_SETTINGS_BYTES; ++i) {
		if (i != Q5_CHECKSUM_OFFSET)
			sum += bytes[i];
	}
	return sum;
}

uint8_t q5_settings_checksum(void);
void q5_refresh_checksum(void);
void q5_nv_int32(unsigned offset, int32_t value);
void q5_nv_float(unsigned offset, float value);
void q5_store_mesh_cell(int32_t value, unsigned index);
void q5_mesh_reset(void);

#endif
