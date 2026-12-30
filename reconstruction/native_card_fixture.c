// ARM test only. Sparse synthetic sectors in emulator SRAM. These
// addresses have no place in a board image or in the file reader.
#include "../src/f103/sd_disk.h"

typedef struct {
	uint32_t removed, fail, reads, writes;
	uint8_t fat[512], data[16][512];
} TestCard;

#define CARD ((volatile TestCard *)0x20008000)

unsigned q5_disk_status(unsigned drive) {
	return drive == 1 && !CARD->removed ? 4 : 1;
}

unsigned q5_disk_read(unsigned drive, void *target, uint32_t sector, unsigned count) {
	if (q5_disk_status(drive) != 4 || count != 1 || sector == CARD->fail)
		return 1;
	const volatile uint8_t *source;
	if (sector == 32)
		source = CARD->fat;
	else if (sector >= 632 && sector < 648)
		source = CARD->data[sector-632];
	else
		return 1;
	++CARD->reads;
	for (unsigned i = 0; i < 512; ++i)
		((uint8_t *)target)[i] = source[i];
	return 0;
}

unsigned q5_disk_write(unsigned drive, const void *input, uint32_t sector, unsigned count) {
	(void)drive;
	(void)input;
	(void)sector;
	(void)count;
	++CARD->writes;
	return 4;
}

unsigned q5_disk_control(unsigned drive, unsigned command, void *data) {
	(void)drive;
	(void)command;
	(void)data;
	return 1;
}
