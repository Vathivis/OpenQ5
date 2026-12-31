// Test-only mechanical feedback. Contact planes come from Python; the
// carriages move only when the simulated receiver accepts a pulse.
#include "../firmware/f103/grid_cycle.h"

typedef struct {
	int32_t tower[3], contact[25][3];
	unsigned late, suppressed, wrong_direction;
	const char *error;
} Rig;

unsigned q5_fixture_cycle_size(void);
void q5_fixture_cycle_state(const Q5GridCycle *g, int32_t *out);
int q5_fixture_cycle_read(Q5GridCycle *g, Rig *rig, uint32_t *out, unsigned count);
int q5_fixture_cycle_map(const Q5GridCycle *g, int16_t *out);
void q5_fixture_cycle_skew(Q5GridCycle *g);

unsigned q5_fixture_cycle_size(void) {
	return sizeof(Q5GridCycle);
}

void q5_fixture_cycle_state(const Q5GridCycle *g, int32_t *out) {
	out[0] = g->requested;
	out[1] = g->stage;
	out[2] = g->level.phase;
	out[3] = g->mask;
	out[4] = g->positive;
	out[5] = g->level.count;
	out[6] = g->approach;
	out[7] = g->xy;
	out[8] = g->down;
	out[9] = g->up;
	out[10] = g->lift;
	out[11] = q5_survey_ready(&g->draft);
	for (unsigned i = 0; i < 3; ++i)
		out[12+i] = g->tower[i];
}

static unsigned acknowledged(const Q5GridCycle *g) {
	return g->approach+g->xy+g->down+g->up+g->lift;
}

static const char *group(Q5GridCycle *g, Rig *rig, uint32_t *trace) {
	unsigned stage = g->stage, phase = g->level.phase, input = 0;
	if (g->mask)
		return "FIXTURE PENDING";
	if (stage == Q5_GRID_MEASURE && (phase == Q5_LEVEL_DOWN || phase == Q5_LEVEL_UP)) {
		if (g->level.count >= 25)
			return "FIXTURE CONTACT INDEX";
		const int32_t *target = rig->contact[g->level.count];
		int32_t distance = rig->tower[0]-target[0];
		if (distance < 0 || rig->tower[1]-target[1] != distance || rig->tower[2]-target[2] != distance)
			return "FIXTURE CONTACT POSITION";
		input = distance ? 0 : 8;
	}
	unsigned late = rig->late && input && phase == Q5_LEVEL_DOWN;
	unsigned sampled = late ? 0 : input;
	unsigned before = acknowledged(g);
	const char *error = q5_grid_poll(g, sampled);
	if (!error)
		error = q5_grid_tick(g, sampled, Q5_GRID_PERIOD);
	if (!error && g->mask)
		error = q5_grid_recheck(g, input);
	if (error)
		return error;
	if (late) {
		if (g->mask)
			return "FIXTURE LATE EDGE";
		rig->late = 0;
		++rig->suppressed;
	}
	if (acknowledged(g) != before)
		return "FIXTURE EARLY ACK";
	unsigned mask = g->mask;
	unsigned direction = mask ? g->positive : 0;
	if (mask & rig->wrong_direction)
		return "FIXTURE DIRECTION";
	*trace = (stage << 12) | (phase << 8) | (direction << 3) | mask;
	if (mask) {
		for (unsigned i = 0; i < 3; ++i)
			if (mask & (1u << i))
				rig->tower[i] += direction & (1u << i) ? 1 : -1;
		error = q5_grid_sent(g);
		if (error)
			return error;
		if (g->mask || acknowledged(g) != before+1)
			return "FIXTURE ACK COUNT";
	}
	for (unsigned i = 0; i < 3; ++i)
		if (g->tower[i] != rig->tower[i])
			return "FIXTURE ACK POSITION";
	return 0;
}

int q5_fixture_cycle_read(Q5GridCycle *g, Rig *rig, uint32_t *out, unsigned count) {
	unsigned i = 0;
	while (i < count && g->stage != Q5_GRID_PARKED && !rig->error) {
		rig->error = group(g, rig, &out[i]);
		if (!rig->error)
			++i;
	}
	return i;
}

int q5_fixture_cycle_map(const Q5GridCycle *g, int16_t *out) {
	if (!q5_grid_complete(g))
		return 0;
	for (unsigned i = 0; i < 25; ++i)
		out[i] = g->draft.map[g->draft.active].height[i];
	return 1;
}

void q5_fixture_cycle_skew(Q5GridCycle *g) {
	++g->tower[0];
}
