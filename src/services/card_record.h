#ifndef OPENQ5_CARD_RECORD_H
#define OPENQ5_CARD_RECORD_H

#include "boundaries.h"
#include "sd_print_state.h"

int openq5_begin_record(Q5PrintState *job, const char *path);
int openq5_record_command(const OpenQ5Record *request);

#endif
