#ifndef OPENQ5_SD_RESUME_H
#define OPENQ5_SD_RESUME_H

void q5_resume_position(void *print);
int q5_resume_print(void *print);
void q5_resume_reopen(void *print);
#ifdef OPENQ5_CHECK_RECOVERY
void openq5_restore_heat(void);
#endif

#endif
