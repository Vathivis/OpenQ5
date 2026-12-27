#ifndef OPENQ5_SD_MKDIR_H
#define OPENQ5_SD_MKDIR_H

#include "sd_directory.h"

unsigned q5_fat_mkdir(const char *path);

static inline void q5_fat_store_cluster(uint8_t *entry, uint32_t cluster) {
	q5_fat_put16(entry + 26, cluster);
	q5_fat_put16(entry + 20, cluster >> 16);
}

#endif
