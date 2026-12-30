// Native delta geometry. Follow kinematics.c and motion_towers.h for
// the 80-step Q5. No pointers to the comparison firmware's fixed RAM.
#include "delta.h"

// The input is nonnegative. Start at a power of two above the root.
unsigned q5_isqrt(unsigned square) {
	if (!square)
		return 0;
	unsigned root = 1u << (16-__builtin_clz(square)/2);
	for (;;) {
		unsigned next = (root+square/root)/2;
		if (next >= root)
			return root;
		root = next;
	}
}

enum { ONE = 1 << 28 };

// Angles are millidegrees. This is used only when loading the geometry.
// Fold to [0, pi/2] and evaluate the sine series in Q28 through x^13.
static int sine(int angle) {
	angle %= 360000;
	int sign = angle >= 180000 ? -1 : 1;
	angle %= 180000;
	if (angle > 90000)
		angle = 180000-angle;
	if (angle == 90000)
		return sign*ONE;
	if (angle == 30000)
		return sign*(ONE/2);
	// 307041569 = round(2^44 * pi / 180000).
	unsigned x = ((uint64_t)angle*307041569+32768) >> 16;
	unsigned square = ((uint64_t)x*x+ONE/2) >> 28;
	int sum = x;
	unsigned term = x;
	for (unsigned i = 2; i <= 12; i += 2) {
		unsigned scaled = ((uint64_t)term*square+ONE/2) >> 28;
		unsigned divisor = i*(i+1);
		term = (scaled+divisor/2)/divisor;
		sum += (i & 2) ? -(int)term : (int)term;
	}
	return sign*sum;
}

#ifdef OPENQ5_ARCS
int q5_sin_q28(int angle) {
	return sine(angle);
}
#endif

static int component(int radius, int angle) {
	// Stock rounds each signed component with floor(value+0.5).
	int64_t scaled = (int64_t)radius*Q5_UNITS*sine(angle);
	int shifted = (scaled+500LL*ONE) >> 28;
	return shifted < 0 ? -((-shifted+999)/1000) : shifted/1000;
}

static int steps(int milli) {
	return milli*Q5_UNITS/1000;
}

int q5_delta_setup(Q5Delta *d, const Q5Machine *m) {
	// Support the stock-size Q5 frame only. These are input bounds for
	// the conversion, not permission to move. Reject unsupported scales,
	// overlapping tower sectors and trims with no reference switch.
	d->height = 0;
	if (m->drive != 3 || m->length[2] <= 0 || m->length[2] > 230000 ||
			m->lift < 0 || m->lift >= m->length[2] ||
			m->printable <= 0 || m->printable > 105000 ||
			m->rod <= 0 || m->rod > 250000 || m->radius <= 0 || m->radius > 125000)
		return 0;
#if OPENQ5_REVISION >= 13
	// Stock first sets the whole-step maximum. Homing then subtracts
	// the unrounded lift before it converts the result to whole steps.
	int height = (steps(m->length[2])*1000-m->lift*Q5_UNITS)/1000;
#else
	int height = steps(m->length[2])-steps(m->lift);
#endif
	d->radius = steps(m->printable);
	if (!height || !d->radius)
		return 0;
	static const int nominal[3] = {210000, 330000, 90000};
	int reference = 0;
	for (unsigned i = 0; i < 3; ++i) {
		int angle = m->angle[i];
		if (m->steps[i] != 1000*Q5_UNITS ||
				angle < nominal[i]-30000 || angle > nominal[i]+30000 ||
				m->tower_radius[i] < -10000 || m->tower_radius[i] > 10000 ||
				m->rod_adjust[i] < -10000 || m->rod_adjust[i] > 10000 ||
				m->offset[i] < 0 || m->offset[i] > 10*Q5_UNITS)
			return 0;
		int radius = m->radius+m->tower_radius[i];
		int rod = steps(m->rod+m->rod_adjust[i]);
		if (radius <= 0 || rod <= steps(radius))
			return 0;
		d->x[i] = component(radius, angle+90000);
		d->y[i] = component(radius, angle);
		d->rod_squared[i] = rod*rod;
		int center = d->rod_squared[i]-d->x[i]*d->x[i]-d->y[i]*d->y[i];
		if (center < (15*Q5_UNITS)*(15*Q5_UNITS))
			return 0;
		d->ceiling[i] = height+q5_isqrt(center);
		// G132 stores longest minus each reading. Back off the
		// switches by these relative distances during alignment.
		d->trim[i] = m->offset[i];
		reference |= !d->trim[i];
	}
	if (!reference)
		return 0;
	d->height = height;
	return 1;
}

// Do not change any output on a rejected target. Check Cartesian limits
// before squaring and apply the height limits to each carriage separately.
int q5_delta_at(const Q5Delta *d, const Q5Point *p, int32_t tower[3]) {
	if (!d->height || p->z < 0 || p->z > d->height ||
			p->x < -d->radius || p->x > d->radius ||
			p->y < -d->radius || p->y > d->radius ||
			p->x*p->x+p->y*p->y > d->radius*d->radius)
		return 0;
	int result[3];
	for (unsigned i = 0; i < 3; ++i) {
		int dx = d->x[i]-p->x, dy = d->y[i]-p->y;
		int square = d->rod_squared[i]-dx*dx-dy*dy;
		if (square <= 0)
			return 0;
		result[i] = p->z+q5_isqrt(square);
		if (result[i] < 15*Q5_UNITS || result[i] > d->ceiling[i])
			return 0;
	}
	for (unsigned i = 0; i < 3; ++i)
		tower[i] = result[i];
	return 1;
}
