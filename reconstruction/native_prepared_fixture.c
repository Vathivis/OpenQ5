// Test-only mechanical model for the prepared survey. The Python test
// supplies tower targets from a separate geometry calculation.
#include "../firmware/f103/level.h"

typedef struct {
	int32_t tower[3];
	unsigned ticks, contacts, closed, stationary, down, up, lateral, late_lateral;
	struct {
		int32_t tower[3];
		int32_t z;
	} node[Q5_GRID_MAX*Q5_GRID_MAX];
} Rig;

unsigned q5_prepared_route_size(void);
unsigned q5_prepared_rig(Q5Level *l, Rig *rig, unsigned until, unsigned max_events);

unsigned q5_prepared_route_size(void) {
	return sizeof(Q5GridRoute);
}

unsigned q5_prepared_rig(Q5Level *l, Rig *rig, unsigned until, unsigned max_events) {
	for (unsigned j = 0; j < max_events; ++j) {
		unsigned prior = l->phase, probe = 0;
		if (prior == until || prior == Q5_LEVEL_COMPLETE)
			return 1;
		if (prior == Q5_LEVEL_DOWN || prior == Q5_LEVEL_UP) {
			if (l->count >= Q5_GRID_MAX*Q5_GRID_MAX)
				return 2;
			const int32_t *target = rig->node[l->count].tower;
			int32_t left = rig->tower[0]-target[0];
			if (left < 0 || left != rig->tower[1]-target[1] || left != rig->tower[2]-target[2] ||
					l->position.z-left != rig->node[l->count].z)
				return 2;
			// Contact occurs with all three towers on the measured plane.
			// On release, the switch stays closed for four upward pulses.
			probe = left <= (prior == Q5_LEVEL_UP ? 3 : 0) ? 8 : 0;
		}
		if (probe && !rig->closed)
			++rig->contacts;
		rig->closed = probe;
		if (l->delay_us != 5000)
			return 3;
		unsigned elapsed = rig->ticks & 1 ? 6000 : 5000;
		if (!q5_level_poll(l, probe) || !q5_level_tick(l, probe, elapsed))
			return 4;
		unsigned last = probe;
		if (rig->late_lateral && prior == Q5_LEVEL_TRAVEL && l->phase == Q5_LEVEL_DOWN)
			last = 8;
		if (l->step && !q5_level_recheck(l, prior, last))
			return 5;
		if ((l->step & ~7u) || (probe && (l->step & ~l->positive)))
			return 6;
		if (l->step) {
			if (prior == Q5_LEVEL_DOWN) {
				if (l->step != 7 || l->positive)
					return 6;
				++rig->down;
			} else if (prior == Q5_LEVEL_UP) {
				if (l->step != 7 || l->positive != 7)
					return 6;
				++rig->up;
			} else {
				++rig->lateral;
			}
		} else if (prior == Q5_LEVEL_DOWN && probe) {
			++rig->stationary;
		}
		++rig->ticks;
		for (unsigned i = 0; i < 3; ++i)
			if (l->step & (1u << i))
				rig->tower[i] += l->positive & (1u << i) ? 1 : -1;
	}
	return 0;
}
