// Test-only mechanical feedback. Contact heights come from an independent
// geometric calculation. Advance virtual carriages using only step masks.
#include "../firmware/f103/level.h"

typedef struct {
	int32_t tower[3];
	unsigned ticks, hits, high, pauses;
	int32_t contact[Q5_GRID_MAX*Q5_GRID_MAX][3];
} Rig;

int q5_fixture_scan(Q5Level *l, Rig *rig, unsigned until, unsigned max_events);

int q5_fixture_scan(Q5Level *l, Rig *rig, unsigned until, unsigned max_events) {
	for (unsigned j = 0; j < max_events; ++j) {
		if (l->phase == until || l->phase == Q5_LEVEL_COMPLETE)
			return 1;
		unsigned probe = 0;
		if (l->phase == Q5_LEVEL_DOWN || l->phase == Q5_LEVEL_UP) {
			if (l->count >= Q5_GRID_MAX*Q5_GRID_MAX)
				return -1;
			const int32_t *target = rig->contact[l->count];
			int left = rig->tower[0]-target[0];
			if (left < 0 || left != rig->tower[1]-target[1] || left != rig->tower[2]-target[2])
				return -2;
			probe = left == 0 ? 8 : 0;
		}
		if (probe && !rig->high)
			++rig->hits;
		rig->high = probe;
		if (!q5_level_tick(l, probe, l->delay_us) || (l->step & ~7u))
			return -3;
		if (probe && (l->step & ~l->positive))
			return -4;
		if (probe && !l->step)
			++rig->pauses;
		++rig->ticks;
		for (unsigned i = 0; i < 3; ++i)
			if (l->step & (1u << i))
				rig->tower[i] += l->positive & (1u << i) ? 1 : -1;
	}
	return 0;
}
