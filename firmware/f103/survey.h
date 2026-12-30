#ifndef OPENQ5_NATIVE_SURVEY_H
#define OPENQ5_NATIVE_SURVEY_H

#include <stdint.h>

// Positions and height corrections use 1/80 mm, as in the Q5 grid patch.
enum { Q5_UNITS = 80, Q5_OUTER = 95*Q5_UNITS, Q5_RIM = 89*Q5_UNITS,
	Q5_GRID_MAX = 13, Q5_HEIGHT_LIMIT = 2*Q5_UNITS };

typedef struct {
	int32_t x, y;
	unsigned index;
} Q5Node;

typedef struct {
	uint16_t grid, rim;
	int16_t height[Q5_GRID_MAX*Q5_GRID_MAX];
} Q5Map;

// Initialize to zero. A completed map stays active throughout the next scan.
typedef struct {
	Q5Map map[2];
	unsigned active, next;
} Q5Survey;

int q5_grid_point(unsigned grid, unsigned rim, unsigned order, Q5Node *point);
int q5_survey_begin(Q5Survey *survey, unsigned grid, unsigned rim);
int q5_survey_next(const Q5Survey *survey, Q5Node *point);
void q5_survey_abort(Q5Survey *survey);
int q5_survey_record(Q5Survey *survey, const Q5Node *point, int height);
#if OPENQ5_REVISION >= 9
int q5_survey_ready(const Q5Survey *survey);
#endif
int q5_survey_correction(const Q5Survey *survey, int x, int y, int *height);

#endif
