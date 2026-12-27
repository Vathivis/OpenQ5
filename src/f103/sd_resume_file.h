#ifndef OPENQ5_SD_RESUME_FILE_H
#define OPENQ5_SD_RESUME_FILE_H

#include "sd_file.h"

#define Q5_RESUME_PATH ((const char *)0x20001ce0)
#define Q5_RESUME_FILE ((Q5File *)0x20001cf0)

void q5_load_resume_file(void);

#endif
