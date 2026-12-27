/* Q5 2.5 on F103. Offsets in comments refer to the unmodified file. */
#include "settings.h"
#include "services.h"
#include "report.h"
#include "state.h"

static volatile uint8_t *const mirror = (volatile uint8_t *)Q5_MIRROR;

// 0x37db0. The checksum covers the settings block, excluding its own byte.
uint8_t q5_settings_checksum(void) {
	uint8_t sum = 0;
	for (unsigned i = 0; i < Q5_SETTINGS_BYTES; ++i) {
		if (i != Q5_CHECKSUM_OFFSET)
			sum += mirror[i];
	}
	return sum;
}

// 0x37e00. Avoid an EEPROM write if the RAM copy is already current.
void q5_refresh_checksum(void) {
	uint8_t sum = q5_settings_checksum();
	if (sum != mirror[Q5_CHECKSUM_OFFSET]) {
		q5_nv_write(Q5_CHECKSUM_OFFSET, &sum, 1);
		mirror[Q5_CHECKSUM_OFFSET] = sum;
	}
}

// The read after each write goes to a temporary. It does not repair
// the in-memory copy if the EEPROM returns a different value.
static void store_word(unsigned offset, const void *value) {
	uint8_t readback[4];
	// Mesh cells start on a halfword boundary. Stock uses one unaligned STR.
	struct __attribute__((packed)) Word { uint32_t bits; };
	uint32_t bits;
	__builtin_memcpy(&bits, value, sizeof(bits));
	q5_nv_write(offset, value, 4);
	((volatile struct Word *)(mirror + offset))->bits = bits;
	q5_nv_read(offset, readback, 4);
}

// 0x5878c
void q5_nv_int32(unsigned offset, int32_t value) {
	store_word(offset, &value);
}

// 0x587b8
void q5_nv_float(unsigned offset, float value) {
	store_word(offset, &value);
}

// 0x3810c. The caller supplies the value before the cell index.
void q5_store_mesh_cell(int32_t value, unsigned index) {
	q5_nv_int32(Q5_MESH_OFFSET + 4 * index, value);
}

// 0x198fa. G33 reset stores all cells, including the four extrapolated ones.
void q5_mesh_reset(void) {
	q5_info_line("Resetting Z correction");
	for (unsigned i = 0; i < Q5_MESH_CELLS; ++i)
		q5_store_mesh_cell(0, i);
}
