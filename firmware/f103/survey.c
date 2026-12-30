// Circular survey derived from the OpenQ5 CFG patch. All storage belongs
// to the caller. A scan can never modify the live map until it is complete.
#include "survey.h"

static int valid(unsigned grid, unsigned rim) {
	return grid >= 5 && grid <= Q5_GRID_MAX && (!rim || rim == 89);
}

static int magnitude(int a) {
	return a < 0 ? -a : a;
}

static int maximum(int a, int b) {
	return a > b ? a : b;
}

static int axis(int i, int j, int last, int rim) {
	int ring = maximum(magnitude(i), magnitude(j));
	if (!ring)
		return 0;
	// Equal radial spacing up to the second outer ring. If requested,
	// put that ring at 89 mm and keep the last one at 95 mm.
	int inner = rim && ring < last;
	unsigned denominator = inner ? last-2 : last;
	unsigned radius = inner ? Q5_RIM : Q5_OUTER;
	unsigned top = magnitude(i)*ring*radius;
	unsigned bottom = denominator*denominator*(i*i+j*j);
	uint64_t square = (uint64_t)top*top;
	int value = 0;
	// Round each axis inward. No soft float or 64-bit division on M3.
	for (int bit = 4096; bit; bit >>= 1) {
		int candidate = value | bit;
		if ((uint64_t)(candidate*candidate)*bottom <= square)
			value = candidate;
	}
	return i < 0 ? -value : value;
}

int q5_grid_point(unsigned grid, unsigned rim, unsigned order, Q5Node *point) {
	if (!valid(grid, rim) || order >= grid*grid)
		return 0;
	unsigned row = order/grid, col = order%grid;
	if (row & 1)
		col = grid-1-col;
	int last = (int)grid-1;
	int i = 2*(int)col-last, j = 2*(int)row-last;
	point->x = axis(i, j, last, rim);
	point->y = axis(j, i, last, rim);
	point->index = row*grid+col;
	return 1;
}

void q5_survey_abort(Q5Survey *survey) {
	survey->map[survey->active ^ 1].grid = 0;
	survey->next = 0;
}

int q5_survey_begin(Q5Survey *survey, unsigned grid, unsigned rim) {
	q5_survey_abort(survey);
	if (!valid(grid, rim))
		return 0;
	Q5Map *draft = &survey->map[survey->active ^ 1];
	draft->grid = grid;
	draft->rim = rim;
	return 1;
}

int q5_survey_next(const Q5Survey *survey, Q5Node *point) {
	const Q5Map *draft = &survey->map[survey->active ^ 1];
	return q5_grid_point(draft->grid, draft->rim, survey->next, point);
}

int q5_survey_record(Q5Survey *survey, const Q5Node *point, int height) {
	Q5Node expected;
	if (!q5_survey_next(survey, &expected) || point->x != expected.x || point->y != expected.y ||
			point->index != expected.index || height < -Q5_HEIGHT_LIMIT || height > Q5_HEIGHT_LIMIT) {
		q5_survey_abort(survey);
		return 0;
	}
	Q5Map *draft = &survey->map[survey->active ^ 1];
	draft->height[point->index] = height;
	if (++survey->next == (unsigned)draft->grid*draft->grid) {
		survey->active ^= 1;
		q5_survey_abort(survey);
	}
	return 1;
}

#if OPENQ5_REVISION >= 9
// A new consumer may take a completed map only after the survey owner
// has finished writing. The owner then keeps it immutable for this job.
int q5_survey_ready(const Q5Survey *survey) {
	if (!survey || survey->active > 1 || survey->next || survey->map[survey->active ^ 1].grid)
		return 0;
	const Q5Map *map = &survey->map[survey->active];
	if (!valid(map->grid, map->rim))
		return 0;
	for (int i = 0; i < map->grid*map->grid; ++i)
		if (magnitude(map->height[i]) > Q5_HEIGHT_LIMIT)
			return 0;
	return 1;
}
#endif

static int distance(int x, int y) {
	// Caller bounds x and y to the Q5 bed envelope.
	unsigned sum = x*x+y*y;
	if (!sum)
		return 0;
	if (sum >= Q5_OUTER*Q5_OUTER)
		return Q5_OUTER;
	unsigned r = 1u << (16-__builtin_clz(sum)/2);
	for (;;) {
		unsigned next = (r+sum/r)/2;
		if (next >= r)
			return r;
		r = next;
	}
}

// A logical cell has 128 units. Hold the edge value on the same ray
// between the last survey ring and the printable radius.
static int span(int r, int center, int rim) {
	if (!rim)
		return (r*center+Q5_OUTER/2)/Q5_OUTER;
	if (r < Q5_RIM)
		return (r*(center-128)+Q5_RIM/2)/Q5_RIM;
	// Inward rounding on both axes can reduce a rim radius by two units.
	if (r >= Q5_OUTER-2)
		return center;
	int width = Q5_OUTER-Q5_RIM;
	return center-128+((r-Q5_RIM)*128+width/2)/width;
}

static int mix(int a, int b, int fraction) {
	return a+(((b-a)*fraction+64) >> 7);
}

int q5_survey_correction(const Q5Survey *survey, int x, int y, int *height) {
	const Q5Map *map = &survey->map[survey->active];
	int n = map->grid;
	int limit = 105*Q5_UNITS;
	if (!valid(n, map->rim) || x < -limit || x > limit || y < -limit || y > limit ||
			x*x+y*y > limit*limit)
		return 0;
	int center = (n-1)*64, r = span(distance(x, y), center, map->rim);
	int extent = maximum(1, maximum(magnitude(x), magnitude(y)));
	int u = center+(x*r+(x < 0 ? -extent/2 : extent/2))/extent;
	int v = center+(y*r+(y < 0 ? -extent/2 : extent/2))/extent;
	int i = u/128, j = v/128;
	if (i == n-1)
		--i;
	if (j == n-1)
		--j;
	const int16_t *z = map->height+i+j*n;
	int a = mix(z[0], z[1], u-i*128);
	int b = mix(z[n], z[n+1], u-i*128);
	*height = mix(a, b, v-j*128);
	return 1;
}
