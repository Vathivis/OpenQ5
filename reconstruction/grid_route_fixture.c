// Batch the real prepared cursor and DDA for the offline ARM comparison.
#include "../firmware/f103/grid_route.h"

typedef struct {
	Q5Path path;
	Q5DDA dda;
} RouteCursor;

unsigned q5_fixture_grid_size(void);
unsigned q5_fixture_grid_total(const Q5GridRoute *route, unsigned grid, unsigned rim);
int q5_fixture_grid_start(RouteCursor *cursor, const Q5GridRoute *route,
	unsigned order, const Q5Line *expected);
int q5_fixture_grid_read(RouteCursor *cursor, uint32_t *words, unsigned capacity);

unsigned q5_fixture_grid_size(void) {
	return sizeof(Q5GridRoute);
}

unsigned q5_fixture_grid_total(const Q5GridRoute *route, unsigned grid, unsigned rim) {
	return route->grid == grid && route->rim == rim ? route->groups : 0;
}

int q5_fixture_grid_start(RouteCursor *cursor, const Q5GridRoute *route,
		unsigned order, const Q5Line *expected) {
	cursor->dda.left = 0;
	return q5_grid_load(route, order, expected, &cursor->path);
}

int q5_fixture_grid_read(RouteCursor *cursor, uint32_t *words, unsigned capacity) {
	unsigned count = 0;
	while (count < capacity) {
		if (!cursor->dda.left) {
			Q5Segment segment;
			int next = q5_path_next(&cursor->path, &segment);
			if (next == 0)
				break;
			if (next < 0 || !q5_dda_begin(&cursor->dda, &segment))
				return -1;
		}
		unsigned mask;
		unsigned delay = q5_dda_next(&cursor->dda, &mask);
		if ((mask | cursor->dda.direction) & ~7u || delay > (UINT32_MAX >> 6))
			return -1;
		words[count++] = (delay << 6) | (cursor->dda.direction << 3) | mask;
	}
	return count;
}
