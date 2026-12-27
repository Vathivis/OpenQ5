#ifndef OPENQ5_POSITION_H
#define OPENQ5_POSITION_H

#include <stdint.h>

void q5_apply_rotation(float x, float y, float z, volatile float *u, volatile float *v, volatile float *w);
void q5_undo_rotation(float x, float y, float z, volatile float *u, volatile float *v, volatile float *w);
void q5_reset_rotation(int silent);
void q5_set_autolevel(unsigned enabled);
void q5_update_current_position(int sync_command);
void q5_set_g92_offsets(float x, float y, float z);

#endif
