// All calibration state is in SRAM. Coordinates use the mounted landscape panel.
#include "diagnostic.h"

typedef struct {
	int left, right, top, bottom, swap, inset;
} Map;

static const Point target[] = {{24,24}, {295,24}, {295,215}, {24,215}, {160,120}};
static Map current;
static Point observed[5], pressed;
static unsigned step, since, calibrating;
static const char *result;
static char axes[26];

static int distance(int a, int b) {
	return a > b ? a-b : b-a;
}

// Round instead of truncating every subpixel toward the first target.
static int scale(int position, int span, int pixels) {
	int n = position*pixels;
	int half = distance(span, 0)/2;
	return (n+(n < 0 ? -half : half))/span;
}

static Point convert(const Map *m, Point raw) {
	int x = m->swap ? raw.y : raw.x;
	int y = m->swap ? raw.x : raw.y;
	Point p;
	p.x = m->inset + scale(x-m->left, m->right-m->left, 319-2*m->inset);
	p.y = m->inset + scale(y-m->top, m->bottom-m->top, 239-2*m->inset);
	return p;
}

static void describe(void) {
	char *p = append(axes, current.swap ? "SWAP XY  " : "XY  ");
	p = append(p, current.right < current.left ? "X REV  " : "X FWD  ");
	append(p, current.bottom < current.top ? "Y REV" : "Y FWD");
}

void diag_touch_init(unsigned lcd) {
	// Reversed landscape endpoints from the Q5 display setup.
	current.left = lcd == 0x8552 ? 3924 : 3836;
	current.right = lcd == 0x8552 ? 352 : 400;
	current.top = lcd == 0x8552 ? 201 : 212;
	current.bottom = lcd == 0x8552 ? 3840 : 3805;
	result = "DEFAULT MAP";
	describe();
}

const char *diag_alignment(void) {
	return result;
}

const char *diag_mapping(void) {
	return axes;
}

const char *diag_pixels(const DiagReadings *r) {
	static char text[28];
	if (!r->x)
		return "PIXEL X:--- Y:---";
	Point p = convert(&current, (Point){r->x, r->y});
	if ((unsigned)p.x > 319 || (unsigned)p.y > 239)
		return "OUTSIDE SCREEN";
	char *end = number(append(text, "PIXEL X:"), p.x);
	number(append(end, " Y:"), p.y);
	return text;
}

static int fit(void) {
	Point *a = observed;
	Map m;
	m.swap = distance(a[1].y, a[0].y) > distance(a[1].x, a[0].x);
	m.inset = 24;
	Point corners[4];
	for (unsigned i = 0; i < 4; ++i)
		corners[i] = m.swap ? (Point){a[i].y, a[i].x} : a[i];
	m.left = (corners[0].x+corners[3].x)/2;
	m.right = (corners[1].x+corners[2].x)/2;
	m.top = (corners[0].y+corners[1].y)/2;
	m.bottom = (corners[2].y+corners[3].y)/2;
	if (distance(m.left, m.right) < 1400 || distance(m.top, m.bottom) < 1400)
		return 0;
	for (unsigned i = 0; i < 5; ++i) {
		Point p = convert(&m, a[i]);
		if (distance(p.x, target[i].x) > 16 || distance(p.y, target[i].y) > 16)
			return 0;
	}
	current = m;
	describe();
	return 1;
}

void diag_begin_targets(unsigned now) {
	calibrating = 1;
	step = 0;
	since = now;
	result = "TAP FIVE TARGETS";
}

Point diag_target(void) {
	return target[step];
}

unsigned diag_target_number(void) {
	return step+1;
}

int diag_next_target(unsigned now) {
	since = now;
	observed[step++] = pressed;
	if (step < 5)
		return 0;
	calibrating = 0;
	result = fit() ? "PASS / RAM ONLY" : "FAIL / MAP UNCHANGED";
	return 1;
}

unsigned diag_gesture(const DiagReadings *r, Point *point) {
	static unsigned samples, released, held, blocked;
	Point raw = {r->x, r->y};
	if (calibrating && r->seconds-since >= 30) {
		calibrating = 0;
		result = "TIMEOUT / MAP UNCHANGED";
		samples = released = held = 0;
		blocked = raw.x || r->touch_error;
		return TIMED_OUT;
	}
	// A timeout must not be interpreted as a finger lifting.
	if (r->touch_error) {
		blocked = 1;
		released = 0;
	} else if (!raw.x) {
		if (++released < 2)
			return IDLE;
		unsigned tap = samples >= 2 && !blocked && !held;
		released = blocked = held = samples = 0;
		if (tap) {
			*point = convert(&current, pressed);
			return TAP;
		}
	} else if (!blocked && !held) {
		released = 0;
		if (samples && (distance(raw.x, pressed.x) > 120 || distance(raw.y, pressed.y) > 120)) {
			blocked = 1;
			return IDLE;
		}
		if (!samples)
			pressed = raw;
		if (++samples == 40) {
			held = 1;
			return HOLD;
		}
	} else {
		released = 0;
	}
	return IDLE;
}
