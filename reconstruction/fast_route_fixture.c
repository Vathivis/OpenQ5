// Collect the rounded ARM route timings without an emulated printer.
#include "../firmware/f103/grid_cycle.h"

typedef struct {
	unsigned segments, groups, minimum, maximum, micros, limited, limited_groups;
} FastRouteStats;

unsigned q5_fixture_fast_cycle_size(void);
int q5_fixture_fast_leg(const Q5GridRoute *route, unsigned order, const Q5Line *expected, FastRouteStats *stats);
int q5_fixture_fast_point(const Q5GridCycle *g, unsigned index, unsigned steps, int height);

unsigned q5_fixture_fast_cycle_size(void) {
	return sizeof(Q5GridCycle);
}

int q5_fixture_fast_point(const Q5GridCycle *g, unsigned index, unsigned steps, int height) {
	return index < Q5_GRID_SIZE*Q5_GRID_SIZE && g->level.count == 1 && g->level.position.z == Q5_GRID_CLEAR &&
		g->down == steps && g->up == steps && !q5_survey_ready(&g->draft) &&
		g->draft.map[g->draft.active ^ 1u].height[index] == height-g->level.nominal;
}

int q5_fixture_fast_leg(const Q5GridRoute *route, unsigned order, const Q5Line *expected, FastRouteStats *stats) {
	Q5Path path;
	if (!q5_grid_load(route, order, expected, &path))
		return 0;
	stats->segments = stats->groups = stats->maximum = stats->micros = stats->limited = stats->limited_groups = 0;
	stats->minimum = UINT32_MAX;
	Q5Segment segment;
	int next;
	while ((next = q5_path_next(&path, &segment)) > 0) {
		Q5DDA dda;
		if (!q5_grid_dda_begin(&dda, &segment))
			return 0;
		unsigned longest = dda.interval+(dda.extra != 0);
		if (dda.interval < stats->minimum)
			stats->minimum = dda.interval;
		if (longest > stats->maximum)
			stats->maximum = longest;
		++stats->segments;
		stats->groups += dda.count;
		unsigned duration = dda.interval*dda.count+dda.extra;
		stats->micros += duration;
		if (duration != segment.micros) {
			++stats->limited;
			stats->limited_groups += dda.count;
		}
	}
	return next == 0;
}
