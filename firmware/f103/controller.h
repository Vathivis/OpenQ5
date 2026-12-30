#ifndef OPENQ5_NATIVE_CONTROLLER_H
#define OPENQ5_NATIVE_CONTROLLER_H

#include "firmware.h"
#include "preview.h"

// DEV-04 is a locked target. Simulated state is never a pin request.
#ifdef OPENQ5_TIMED
#include "timing.h"
int q5_sim_grid(Q5State *app, unsigned grid, unsigned rim);
int q5_saved_heat(Q5HeatGain gain[2]);
#endif
const char *q5_inspect_heat(Q5HeatGain gain[2]);
const char *q5_read_start(DiagCard *summary);
void q5_read_end(void);
const char *q5_job_open(Q5State *app, Q5Stream *stream, unsigned index);
void q5_job_close(void);

int q5_sim_active(void);
int q5_sim_command(Q5State *app, const char *line);
int q5_sim_start(Q5State *app, enum Q5PreviewSource source, unsigned file);
void q5_sim_service(Q5State *app);
void q5_sim_stop(void);
void q5_sim_toggle(void);
const Q5Preview *q5_sim_view(void);
const char *q5_sim_title(void);
const char *q5_sim_status(void);
unsigned q5_sim_progress(void);
#if OPENQ5_REVISION >= 9
int q5_sim_line(char text[48]);
const Q5Map *q5_sim_map(void);
unsigned q5_sim_enabled(void);
int q5_sim_enable(const Q5State *app, unsigned enabled);
#endif

#endif
