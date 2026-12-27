#ifndef OPENQ5_DISPLAY_DISPATCH_IO_H
#define OPENQ5_DISPLAY_DISPATCH_IO_H

#include "command.h"
#include "tool_control.h"

void q5_save_resume_position(void);
void q5_stop_machine(int fatal);
void q5_home_axes(int x, int y, int z);
void q5_home_cartesian(int x, int y, int z);
void q5_level_point(int point);
void q5_level_raise(float step);
void q5_level_lower(float step);
void q5_level_record(float x, float y, float z);

#endif
