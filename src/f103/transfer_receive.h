#ifndef OPENQ5_TRANSFER_RECEIVE_H
#define OPENQ5_TRANSFER_RECEIVE_H

#include "sd_file.h"
#include "transfer_status.h"

#define Q5_UPLOAD_FILE ((Q5File *)(Q5_TRANSFER_BASE + 0x3d8))
#define Q5_UPLOAD_FAILURE Q5_U8(Q5_TRANSFER_BASE + 0x600)
#define Q5_UPLOAD_FAILED_AT Q5_U32(Q5_TRANSFER_BASE + 0x604)
#define Q5_UPLOAD_CHECKED_AT Q5_U32(Q5_TRANSFER_BASE + 0x608)
#define Q5_UPLOAD_RESULT Q5_U32(Q5_TRANSFER_BASE + 0xb10)
#define Q5_UPLOAD_PATH ((uint8_t *)(Q5_TRANSFER_BASE + 0xb50))

void q5_transfer_receive(const uint8_t *input, unsigned count);

#endif
