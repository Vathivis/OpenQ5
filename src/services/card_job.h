#ifndef OPENQ5_CARD_JOB_H
#define OPENQ5_CARD_JOB_H

#include "boundaries.h"
#include "sd_print_state.h"

// Replacement policy for the missing services. All storage operations use
// the reconstructed FAT implementation. Only test links use these functions.
int openq5_register_card(Q5PrintState *job);
int openq5_prepare_card(Q5PrintState *job);
int openq5_mount_card(Q5PrintState *job);
int openq5_release_card(Q5PrintState *job);
int openq5_list_files(const char *folder);
int openq5_remove_file(Q5PrintState *job, const char *name);
int openq5_abort_print(Q5PrintState *job);
#ifdef OPENQ5_INSPECT_JOB
void openq5_finish_inspection(int stopped);
#endif
int openq5_remove_recovery(void);
int openq5_job_busy(const Q5PrintState *job);
#ifdef OPENQ5_GUARD_SELECTION
int openq5_clear_selection(Q5PrintState *job);
#endif
void openq5_decline_upload(Q5PrintState *job);
int openq5_select_job(Q5PrintState *job, const char *path);
int openq5_start_job(Q5PrintState *job);
int openq5_start_named(Q5PrintState *job, const char *name);
int openq5_pause_job(Q5PrintState *job);
int openq5_report_progress(Q5PrintState *job);
int openq5_job_poll(Q5PrintState *job);
int openq5_card_command(const OpenQ5CardCommand *request, int reject_uploads);

#endif
