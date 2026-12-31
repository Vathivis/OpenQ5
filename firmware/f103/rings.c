#include "rings.h"

#if OPENQ5_REVISION >= 22
enum { INNER_GRID = 10, INNER_RADIUS = 77*Q5_UNITS, RING_POINTS = 36 };

// Radii 83, 89 and 95 mm in 1/80 mm steps. Each entry truncates
// r*(cos(theta), sin(theta)) toward zero, theta=(400-40*k+30*j)/3 degrees.
// The offline geometry comparison checks every entry, including exact axes.
static const int16_t ring_xy[][RING_POINTS][2] = {
	{
		{-4556, 4829}, {-5326, 3965}, {-5933, 2980}, {-6361, 1904},
		{-6595, 770}, {-6628, -386}, {-6461, -1531}, {-6096, -2629},
		{-5547, -3648}, {-4829, -4556}, {-3965, -5326}, {-2980, -5933},
		{-1904, -6361}, {-770, -6595}, {386, -6628}, {1531, -6461},
		{2629, -6096}, {3648, -5547}, {4556, -4829}, {5326, -3965},
		{5933, -2980}, {6361, -1904}, {6595, -770}, {6628, 386},
		{6461, 1531}, {6096, 2629}, {5547, 3648}, {4829, 4556},
		{3965, 5326}, {2980, 5933}, {1904, 6361}, {770, 6595},
		{-386, 6628}, {-1531, 6461}, {-2629, 6096}, {-3648, 5547},
	},
	{
		{-3560, 6166}, {-4576, 5454}, {-5454, 4576}, {-6166, 3560},
		{-6690, 2435}, {-7011, 1236}, {-7120, 0}, {-7011, -1236},
		{-6690, -2435}, {-6166, -3560}, {-5454, -4576}, {-4576, -5454},
		{-3560, -6166}, {-2435, -6690}, {-1236, -7011}, {0, -7120},
		{1236, -7011}, {2435, -6690}, {3560, -6166}, {4576, -5454},
		{5454, -4576}, {6166, -3560}, {6690, -2435}, {7011, -1236},
		{7120, 0}, {7011, 1236}, {6690, 2435}, {6166, 3560},
		{5454, 4576}, {4576, 5454}, {3560, 6166}, {2435, 6690},
		{1236, 7011}, {0, 7120}, {-1236, 7011}, {-2435, 6690},
	},
	{
		{-2179, 7280}, {-3410, 6791}, {-4538, 6096}, {-5528, 5215},
		{-6349, 4176}, {-6978, 3010}, {-7395, 1752}, {-7587, 441},
		{-7548, -882}, {-7280, -2179}, {-6791, -3410}, {-6096, -4538},
		{-5215, -5528}, {-4176, -6349}, {-3010, -6978}, {-1752, -7395},
		{-441, -7587}, {882, -7548}, {2179, -7280}, {3410, -6791},
		{4538, -6096}, {5528, -5215}, {6349, -4176}, {6978, -3010},
		{7395, -1752}, {7587, -441}, {7548, 882}, {7280, 2179},
		{6791, 3410}, {6096, 4538}, {5215, 5528}, {4176, 6349},
		{3010, 6978}, {1752, 7395}, {441, 7587}, {-882, 7548},
	},
};

static int inward(int axis, unsigned radius, unsigned bottom) {
	unsigned top = (axis < 0 ? -axis : axis)*radius;
	uint64_t square = (uint64_t)top*top;
	int value = 0;
	// Find the largest integer projection inside the exact radial bound.
	for (int bit = 4096; bit; bit >>= 1) {
		int candidate = value | bit;
		if ((uint64_t)(candidate*candidate)*bottom <= square)
			value = candidate;
	}
	return axis < 0 ? -value : value;
}

int q5_rings_point(unsigned order, Q5Node *out) {
	if (order >= Q5_RINGS_COUNT)
		return 0;
	if (order < INNER_GRID*INNER_GRID) {
		const int last = INNER_GRID-1;
		unsigned row = order/INNER_GRID, col = order%INNER_GRID;
		if (row & 1)
			col = last-col;
		int x = 2*(int)col-last, y = 2*(int)row-last;
		int ax = x < 0 ? -x : x, ay = y < 0 ? -y : y;
		unsigned radius = (ax > ay ? ax : ay)*INNER_RADIUS;
		unsigned bottom = last*last*(x*x+y*y);
		out->x = inward(x, radius, bottom);
		out->y = inward(y, radius, bottom);
		out->index = row*INNER_GRID+col;
	} else {
		unsigned index = order-INNER_GRID*INNER_GRID;
		const int16_t *xy = ring_xy[index/RING_POINTS][index%RING_POINTS];
		out->x = xy[0];
		out->y = xy[1];
		out->index = order;
	}
	return 1;
}
#endif
