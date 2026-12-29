#include "sd_disk.h"
#include "sd_block_io.h"

unsigned q5_disk_initialize(unsigned drive) {
	if (drive != 1 && drive != 2)
		return *(volatile uint8_t *)0x200028b4;
#ifdef OPENQ5_SIMULATED_BOARD
	// Report an uninitialized drive to FAT. A failed identification
	// must not proceed to the first block request.
	return q5_sd_init() != 0;
#else
	q5_sd_init();
	return 0;
#endif
}

unsigned q5_disk_status(unsigned drive) {
	return drive != 1 && drive != 2;
}

unsigned q5_disk_read(unsigned drive, void *buffer, uint32_t sector, unsigned count) {
	if (drive != 1)
		return 4;
	return q5_sd_read_blocks(buffer, sector, count) != 0;
}

// A transfer error maps to 4 on write and 1 on read.
unsigned q5_disk_write(unsigned drive, const void *buffer, uint32_t sector, unsigned count) {
	if (drive != 1 || q5_sd_write_blocks(buffer, sector, count))
		return 4;
	return 0;
}

unsigned q5_disk_control(unsigned drive, unsigned command, void *data) {
	(void)command;
	(void)data;
	return q5_disk_status(drive) ? 4 : 0;
}
