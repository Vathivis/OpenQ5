#ifndef OPENQ5_DISPLAY_DISPATCH_IO_H
#define OPENQ5_DISPLAY_DISPATCH_IO_H

#include "command.h"
#include "stop.h"
#include "tool_control.h"

void q5_save_resume_position(void);
void q5_home_axes(int x, int y, int z);
void q5_home_cartesian(int x, int y, int z);
// The original panel wrapper preserves these four incoming registers.
// A caller without that state may only request a defined delta grid point.
typedef struct {
	float x, y;        // R11, R4
	int32_t col, row;  // R9, R7
} Q5LevelInputs;

void q5_level_point(int point, const Q5LevelInputs *inputs);
void q5_level_raise(float step);
void q5_level_lower(float step);
void q5_level_record(float x, float y, float z);

#endif
