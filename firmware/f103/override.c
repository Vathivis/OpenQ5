#include "override.h"

// Match the Q5 percentage limits in src/f103/extruder.c. This planner
// accepts only T0 and linear filament length. It has no volumetric mode.
int q5_override_set(Q5Override *o, const Q5GCode *cmd) {
	int speed = cmd->code == 220;
	if (cmd->group != 'M' || (!speed && cmd->code != 221))
		return 0;
	unsigned allowed = Q5_ARG('S') | (speed ? 0 : Q5_ARG('T'));
	if ((cmd->present & ~allowed) || ((cmd->present & Q5_ARG('T')) && cmd->argument['T'-'A']))
		return 0;
	int value = cmd->present & Q5_ARG('S') ? cmd->argument['S'-'A'] : 100*Q5_SCALE;
	if (value%Q5_SCALE)
		return 0;
	int percent = value/Q5_SCALE;
	if (percent < 25)
		percent = 25;
	if (speed)
		o->speed = percent > 500 ? 500 : percent;
	else
		o->flow = percent > 200 ? 200 : percent;
	return 1;
}

enum Q5Plan q5_override_line(Q5Override *o, Q5Travel *t) {
	if (!t->ready || o->speed < 25 || o->speed > 500 || o->flow < 25 || o->flow > 200 ||
			!t->next.feed || t->next.feed > 12000 || !t->next.steps_e || t->next.steps_e > 1000 ||
			t->extrusion < -2000000 || t->extrusion > 2000000 ||
			o->remainder <= -100 || o->remainder >= 100)
		return Q5_LIMIT;
	unsigned rate = t->next.feed*o->speed/100;
	if (!rate)
		return Q5_LIMIT;
	if (rate > 12000)
		rate = 12000;
	// Scale each signed delta, never the absolute E coordinate. The
	// unspent fraction survives a G92, retraction or percentage change.
	int scaled = t->extrusion*(int)o->flow+o->remainder;
	int limit = 2000*(int)t->next.steps_e;
	if (scaled > limit*100 || scaled < -limit*100)
		return Q5_LIMIT;
	o->programmed = t->next.feed;
	o->remainder = scaled%100;
	t->extrusion = scaled/100;
	if (!t->has_path && !t->extrusion)
		return Q5_MODAL;
	if (t->has_path) {
		t->path.line.feed = rate;
		t->path.speed = rate*Q5_UNITS/60;
	}
	t->next.feed = rate;
	return Q5_LINE;
}
