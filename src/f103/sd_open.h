#ifndef OPENQ5_SD_OPEN_H
#define OPENQ5_SD_OPEN_H

#include "sd_file.h"

enum { Q5_CREATE_NEW = 4, Q5_CREATE_ALWAYS = 8, Q5_OPEN_ALWAYS = 16 };

unsigned q5_file_open(Q5File *file, const char *path, unsigned mode);

#endif
