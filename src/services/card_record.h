#ifndef OPENQ5_CARD_RECORD_H
#define OPENQ5_CARD_RECORD_H

#include "boundaries.h"
#include "sd_print_state.h"

// The three recording operations return nonzero on success.
int openq5_begin_record(Q5PrintState *job, const char *path);
int openq5_write_record(Q5PrintState *job, const void *slot);
int openq5_end_record(Q5PrintState *job);

// The boundary adapter also handles a reported operation failure.
int openq5_record_command(const OpenQ5Record *request);

#endif
