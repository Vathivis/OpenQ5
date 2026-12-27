#ifndef OPENQ5_CORRECTION_H
#define OPENQ5_CORRECTION_H

#include <stdint.h>

typedef struct {
	uint32_t reserved[2];
	int32_t delta_spacing, radius;
	int32_t x_spacing, x_origin;
	int32_t y_spacing, y_origin;
	int32_t fade_start, fade_end;
	uint8_t enabled;
} Q5Correction;

void q5_correction_enable(Q5Correction *grid, int persist);
void q5_correction_disable(Q5Correction *grid, int persist);
void q5_correction_report(const Q5Correction *grid);
int32_t q5_z_correction(const Q5Correction *grid, int32_t x, int32_t y, int32_t z);
void q5_mesh_edit(const Q5Correction *grid, float x, float y, float adjustment);
void q5_mesh_list(const Q5Correction *grid);

#endif
