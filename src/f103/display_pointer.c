#include "display_pointer.h"
#include "display_touch.h"
#include "registers.h"
#ifdef OPENQ5_INSPECTION_PANEL
#include "inspection_panel.h"
#endif

enum {
	CAL = 0x20002798, RAW_X = CAL + 16, RAW_Y = CAL + 20,
	MIN_X = CAL + 24, MAX_X = CAL + 28, MIN_Y = CAL + 32, MAX_Y = CAL + 36,
	PREV_X = CAL + 40, PREV_Y = CAL + 44, SENT_X = 0x2000ce20, SENT_Y = SENT_X + 4
};
#define POSITION ((Q5Pointer *)0x2000cdf0)
#define CHANGED ((Q5Pointer *)0x2000cde4)
#define PENDING ((Q5Pointer *)0x2000cdd8)

void q5_touch_calibrate(int x0, int x1, int y0, int y1) {
	Q5_I32(CAL) = x0;
	Q5_I32(CAL + 4) = x1;
	Q5_I32(CAL + 8) = y0;
	Q5_I32(CAL + 12) = y1;
}

static int scale(int raw, int a, int b, int extent) {
	// SDIV yields zero for a zero divisor with the stock trap setting.
	return a == b ? 0 : (raw - a) * extent / (b - a);
}

void q5_touch_map(void) {
	int x0 = Q5_I32(CAL), x1 = Q5_I32(CAL + 4);
	int y0 = Q5_I32(CAL + 8), y1 = Q5_I32(CAL + 12);
	Q5_I32(MAX_X) = x0 > x1 ? x0 : x1;
	Q5_I32(MIN_X) = x0 < x1 ? x0 : x1;
	Q5_I32(MAX_Y) = y0 > y1 ? y0 : y1;
	Q5_I32(MIN_Y) = y0 < y1 ? y0 : y1;
	// Stock updates only the low halfword in each raw coordinate slot.
	q5_touch_read((uint16_t *)RAW_X, (uint16_t *)RAW_Y);
	int raw_x = Q5_I32(RAW_X), raw_y = Q5_I32(RAW_Y);
	int x = -1, y = -1;
	if (raw_y >= Q5_I32(MIN_X) && raw_y <= Q5_I32(MAX_X) &&
			raw_x >= Q5_I32(MIN_Y) && raw_x <= Q5_I32(MAX_Y)) {
		x = scale(raw_y, x0, x1, 319);
		y = 240 - scale(raw_x, y0, y1, 239);
	}
#ifdef OPENQ5_INSPECTION_PANEL
	// A contact outside calibration maps to (-1, -1), just like
	// a release. Only the converter can tell those cases apart.
	if (q5_touch_status() == 1)
		openq5_panel_position(x, y);
#endif
	// The first valid reading after a release seeds the next position.
	int old_x = Q5_I32(PREV_X), old_y = Q5_I32(PREV_Y);
	Q5_I32(PREV_X) = x;
	Q5_I32(PREV_Y) = y;
	if (x == -1 || y == -1 || old_x == -1 || old_y == -1)
		q5_touch_move(-1, -1);
	else
		q5_touch_move(old_x, old_y);
}

static unsigned distance(int a, int b) {
	return a < b ? (unsigned)b - a : (unsigned)a - b;
}

void q5_touch_move(int x, int y) {
	if ((int)(distance(x, Q5_I32(SENT_X)) + distance(y, Q5_I32(SENT_Y))) >= 3) {
		Q5_I32(SENT_X) = x;
		Q5_I32(SENT_Y) = y;
		q5_touch_position(x, y);
	}
}

void q5_touch_position(int x, int y) {
	int pressed = x >= 0 && y >= 0;
	if (pressed) {
		POSITION->x = x;
		POSITION->y = y;
	}
	POSITION->pressed = pressed;
	q5_touch_change(POSITION);
}

// The three extra bytes also participate in the stock 12-byte comparison.
static int different(const Q5Pointer *a, const Q5Pointer *b) {
	return a->x != b->x || a->y != b->y || a->pressed != b->pressed ||
		a->detail[0] != b->detail[0] || a->detail[1] != b->detail[1] || a->detail[2] != b->detail[2];
}

void q5_touch_change(const Q5Pointer *point) {
	if (different(point, CHANGED)) {
		*CHANGED = *point;
		q5_touch_store(point);
	}
}

void q5_touch_store(const Q5Pointer *point) {
	// Stock Thumb callback token for the input dispatcher at file offset 0x71eec.
	Q5_U32(0x2000ce44) = 0x08078eed;
	if (different(PENDING, point))
		*PENDING = *point;
}

int q5_touch_load(Q5Pointer *point) {
	*point = *PENDING;
	return point->pressed != 0;
}
