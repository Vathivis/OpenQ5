#ifndef OPENQ5_SD_LIST_H
#define OPENQ5_SD_LIST_H

#include "sd_directory.h"

typedef struct {
	uint32_t size;
	uint16_t date, time;
	uint8_t attributes, name[13];
	uint8_t *long_name;
	uint32_t capacity;
} Q5FileInfo;

_Static_assert(offsetof(Q5FileInfo, long_name) == 24, "F103 long name destination");
_Static_assert(sizeof(Q5FileInfo) == 32, "F103 file information");

void q5_fat_file_info(const Q5FatDirectory *dir, Q5FileInfo *info);
unsigned q5_directory_open(Q5FatDirectory *dir, const char *path);
unsigned q5_directory_read(Q5FatDirectory *dir, Q5FileInfo *info);

#ifdef OPENQ5_NATIVE
#if OPENQ5_REVISION >= 14
void openq5_check_update_name(const Q5FatDirectory *dir);
#endif
unsigned openq5_next_entry(Q5FatDirectory *dir, Q5FileInfo *info, uint32_t *cluster);
#endif

#endif
