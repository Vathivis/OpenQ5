#ifndef OPENQ5_TRANSFER_UPDATE_H
#define OPENQ5_TRANSFER_UPDATE_H

#include "sd_file.h"

typedef struct {
	Q5File file;
	uint32_t size, offset;
	uint8_t state;
	uint32_t limit, attempts, last, started, block, progress;
	uint8_t error;
} Q5WifiUpdate;

#define Q5_WIFI_UPDATE ((Q5WifiUpdate *)0x2000b158)

enum { Q5_WIFI_IDLE, Q5_WIFI_CONNECT, Q5_WIFI_SYNC, Q5_WIFI_BEGIN, Q5_WIFI_DATA, Q5_WIFI_CLOSE };

void q5_wifi_update_step(void);

#endif
