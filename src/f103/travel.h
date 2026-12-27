#ifndef OPENQ5_TRAVEL_H
#define OPENQ5_TRAVEL_H

#include <stdint.h>

// The original application uses this value to keep a coordinate or the feed rate.
#define Q5_UNCHANGED 999999.0f

void q5_report_position(const char *error);
void q5_set_speed(int percent);
void q5_set_flow(int percent);
void q5_select_extruder(unsigned index);
int q5_position_allowed(float x, float y, float z);
int q5_move_to(float x, float y, float z, float e, float feed);
void q5_restore_coordinates(int x, int y, int z, int e, float feed);
int q5_move_to_real(float x, float y, float z, float e, float feed, int optimize);
void q5_relative_move(int32_t x, int32_t y, int32_t z, int32_t e, float feed, int wait, int optimize);

#endif
