#ifndef OPENQ5_SD_CONFIG_REPORT_H
#define OPENQ5_SD_CONFIG_REPORT_H

#include <stdint.h>

void q5_report_config(void);
uint8_t *q5_path_last(const uint8_t *text, int ch);

#endif
