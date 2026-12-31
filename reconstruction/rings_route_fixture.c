// Expose the private survey state to the offline regression only.
#include <stddef.h>
#include "../firmware/f103/reference.h"

int q5_fixture_rings_private(const Q5GridCycle *g);
void q5_fixture_rings_offsets(unsigned out[8]);
void q5_fixture_report_layout(unsigned out[7]);

int q5_fixture_rings_private(const Q5GridCycle *g) {
	return !g->level.survey && !g->draft.next && !g->draft.map[0].grid && !g->draft.map[1].grid;
}

void q5_fixture_rings_offsets(unsigned out[8]) {
	out[0] = offsetof(Q5GridCycle, level.count);
	out[1] = offsetof(Q5GridCycle, route.rings);
	out[2] = offsetof(Q5GridCycle, route.grid);
	out[3] = offsetof(Q5GridCycle, xy);
	out[4] = offsetof(Q5GridCycle, lift);
	out[5] = offsetof(Q5GridCycle, up);
	out[6] = offsetof(Q5GridCycle, ring_height);
	out[7] = offsetof(Q5GridCycle, route.groups);
}

// Relocate the completed cycle into the two linked application images.
void q5_fixture_report_layout(unsigned out[7]) {
	out[0] = sizeof(Q5Reference);
	out[1] = offsetof(Q5Reference, counts);
	out[2] = offsetof(Q5Reference, grid);
	out[3] = offsetof(Q5GridCycle, route);
	out[4] = offsetof(Q5GridCycle, level.route);
	out[5] = offsetof(Q5GridCycle, level.ring_height);
	out[6] = offsetof(Q5GridCycle, ring_height);
}
