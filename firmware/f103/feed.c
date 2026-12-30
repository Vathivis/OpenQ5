// Four-axis scheduling in RAM. No access to a motor driver.
#include "feed.h"

static unsigned divide_up(unsigned n, unsigned divisor) {
	return n/divisor+(n%divisor != 0);
}

static void clear(Q5Feed *f) {
	f->delay_us = f->step = f->positive = 0;
}

int q5_feed_begin(Q5Feed *f, Q5Travel *travel) {
	clear(f);
	f->travel = 0;
	if (!travel->ready)
		return 0;
	travel->ready = 0;
	unsigned steps = travel->next.steps_e;
	if (!steps || steps > 1000 || !travel->next.feed || travel->next.feed > 12000 ||
			travel->extrusion < -2000000 || travel->extrusion > 2000000)
		return 0;
	unsigned e = travel->extrusion < 0 ? -travel->extrusion : travel->extrusion;
	// Without XYZ motion, split into portions of at most 1 mm of filament.
	unsigned count = travel->has_path ? travel->path.count : divide_up(e, steps);
	if (!count || count > 2000 || travel->path.index || divide_up(e, count) > Q5_MAX_TICKS)
		return 0;
	f->segments = count;
	f->issued = f->dda.left = 0;
	f->quotient = e/count;
	f->remainder = e%count;
	f->fraction = count/2;
	f->travel = travel;
	return 1;
}

// Use a second integer accumulator to share E steps among all chords.
// This preserves the requested total across both retracts and short lines.
static int segment(Q5Feed *f) {
	Q5Travel *t = f->travel;
	f->e_steps = f->quotient;
	f->fraction += f->remainder;
	if (f->fraction >= f->segments) {
		f->fraction -= f->segments;
		++f->e_steps;
	}
	Q5Segment piece;
	if (t->has_path) {
		if (q5_path_next(&t->path, &piece) != 1)
			return 0;
	} else {
		piece.change[0] = piece.change[1] = piece.change[2] = 0;
		unsigned speed = t->next.feed*t->next.steps_e;
		piece.micros = f->e_steps*divide_up(60000000, speed);
	}
	// E may need more events than the fastest tower. Never shorten
	// the time requested by the path or exceed the common tick limit.
	unsigned minimum = f->e_steps*Q5_MIN_TICK_US;
	if (piece.micros < minimum)
		piece.micros = minimum;
	Q5DDA *d = &f->dda;
	if (!q5_dda_begin(d, &piece))
		return 0;
	if (f->e_steps > d->count) {
		d->count = d->left = f->e_steps;
		for (unsigned i = 0; i < 3; ++i)
			d->error[i] = d->count/2;
		d->interval = piece.micros/d->count;
		d->extra = piece.micros%d->count;
	}
	f->e_error = d->count/2;
	++f->issued;
	return 1;
}

static int discard(Q5Feed *f, Q5Position *p) {
	clear(f);
	f->dda.left = 0;
	f->travel = 0;
	p->located = 0;
	return -1;
}

int q5_feed_next(Q5Feed *f, Q5Position *p, unsigned interlocks, int extrusion_ready) {
	clear(f);
	Q5Travel *t = f->travel;
	if (!t || !p->located || interlocks || (t->extrusion && !extrusion_ready))
		return discard(f, p);
	if (!f->dda.left) {
		if (f->issued == f->segments) {
			t->ready = 1;
			if (!q5_commit_travel(p, t)) {
				t->ready = 0;
				return discard(f, p);
			}
			f->travel = 0;
			return 0;
		}
		if (!segment(f))
			return discard(f, p);
	}
	f->delay_us = q5_dda_next(&f->dda, &f->step);
	if (f->delay_us < Q5_MIN_TICK_US)
		return discard(f, p);
	f->positive = f->dda.direction | (t->extrusion > 0 ? 8u : 0u);
	f->e_error += f->e_steps;
	if (f->e_error >= f->dda.count) {
		f->e_error -= f->dda.count;
		f->step |= 8;
	}
	return 1;
}
