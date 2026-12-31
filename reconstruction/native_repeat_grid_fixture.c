// Feed independently computed groups to the ARM code. The received bit
// pattern specifies elapsed time, probe inputs and the expected step pins.
#include "../firmware/f103/grid_cycle.h"

unsigned q5_fixture_replay(Q5GridCycle *g, const uint32_t *events, unsigned count, const char **error);
int q5_fixture_heights(const Q5GridCycle *g, int16_t *out);

static const char *event(Q5GridCycle *g, uint32_t word) {
	unsigned period = word >> 16;
	unsigned before = (word & (1u << 6)) ? 8 : 0;
	unsigned edge = (word & (1u << 7)) ? 8 : 0;
	unsigned after = (word & (1u << 8)) ? 8 : 0;
	if (g->stage != ((word >> 12) & 7) || g->level.phase != ((word >> 9) & 7))
		return "PHASE";
	if (q5_grid_period(g) != period)
		return "PERIOD";
	const char *error = q5_grid_poll(g, before);
	if (!error)
		error = q5_grid_tick(g, before, period);
	if (!error && g->mask)
		error = q5_grid_recheck(g, edge);
	if (error)
		return error;
	if (g->mask != (word & 7) || ((g->positive ^ (word >> 3)) & g->mask))
		return "STEP";
	if (!g->mask)
		return 0;
	error = q5_grid_sent(g);
	return error ? error : q5_grid_poll(g, after);
}

unsigned q5_fixture_replay(Q5GridCycle *g, const uint32_t *events, unsigned count, const char **error) {
	*error = 0;
	for (unsigned i = 0; i < count; ++i) {
		*error = event(g, events[i]);
		if (*error)
			return i;
	}
	return count;
}

int q5_fixture_heights(const Q5GridCycle *g, int16_t *out) {
	if (!q5_grid_complete(g))
		return 0;
	for (unsigned i = 0; i < 100; ++i)
		out[i] = g->draft.map[g->draft.active].height[i];
	return 1;
}
