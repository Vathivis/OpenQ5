#include "display_calibration.h"
#include "display_choices.h"
#include "display_dialog.h"
#include "display_navigation.h"
#include "display_pointer.h"
#include "display_targets.h"
#include "display_touch.h"
#include "numbers.h"
#include "nv.h"
#include "single_runtime.h"
#include "thermal_periodic.h"

enum { MIRROR = 0x20009a28, LANGUAGE = Q5_UI + 0x84 };
#define TOKEN(offset) ((const uint8_t *)Q5_RESOURCE(offset))

typedef struct {
	int16_t x, y;
} Sample;

void q5_touch_save(int left, int right, int top, int bottom) {
	uint16_t value[] = {left, right, top, bottom};
	for (int i = 0; i < 4; ++i) {
		uint16_t offset = 0x7ef + 2 * i;
		q5_nv_write(offset, &value[i], 2);
		// The mirror starts on an odd address.
		Q5_U8(MIRROR + offset) = value[i];
		Q5_U8(MIRROR + offset + 1) = value[i] >> 8;
	}
}

static void target(int x, int y) {
	q5_gui_hline(y, x - 12, x + 13);
	q5_gui_vline(x, y - 12, y + 13);
	q5_gui_point(x + 1, y + 1);
	q5_gui_point(x - 1, y + 1);
	q5_gui_point(x + 1, y - 1);
	q5_gui_point(x - 1, y - 1);
	q5_gui_circle(x, y, 6);
	if (Q5_U8(LANGUAGE) == 3)
		q5_draw_text_at(TOKEN(0x5995c), 80, 85);
	else
		q5_draw_text_at(Q5_U8(LANGUAGE) == 2 ? TOKEN(0x59974) : TOKEN(0x59984), 100, 85);
}

static Sample read_target(void) {
	for (;;) {
		do {
			q5_periodic_service();
		} while (q5_touch_status() != 1);
		int y = q5_touch_x();
		int x = q5_touch_y();
		while (q5_touch_status() != 2)
			q5_periodic_service();
		if (x >= 51 && x < 4060 && y >= 51 && y < 4060)
			return (Sample){x, y};
	}
}

static unsigned distance_squared(Sample a, Sample b) {
	int x = a.x - b.x, y = a.y - b.y;
	return x * x + y * y;
}

static unsigned gap(int a, int b) {
	return a < b ? b - a : a - b;
}

static int ratio(unsigned a, unsigned b, float low) {
	float k = q5_float_divide(q5_uint_to_float(a), q5_uint_to_float(b));
	// Preserve the two ARM flag tests, including their unordered result.
	if (!(q5_float_compare_flags(k, low) & 0x20000000u))
		return 0;
	return (q5_float_reverse_flags(k, 0x1.666668p+0f) & 0x60000000u) == 0x20000000u;
}

static int consistent(Sample a, Sample b, Sample c, Sample d, Sample center) {
	unsigned top = distance_squared(a, b), bottom = distance_squared(c, d);
	// The lower limit is one float above the nearest representation of 0.7.
	return ratio(top, bottom, 0x1.666668p-1f) && top && bottom &&
		ratio(distance_squared(a, c), distance_squared(b, d), 0x1.666668p-1f) &&
		ratio(distance_squared(b, c), distance_squared(a, d), 0x1.666668p-1f) &&
		ratio(gap(center.x, a.x), gap(center.x, d.x), 0.6f) &&
		ratio(gap(center.y, a.y), gap(center.y, d.y), 0.6f) &&
		ratio(gap(center.x, b.x), gap(center.x, c.x), 0.6f) &&
		ratio(gap(center.y, b.y), gap(center.y, c.y), 0.6f);
}

void q5_touch_setup_screen(void) {
	q5_text_background(0xff0000);
	q5_text_foreground(0xffffff);
	q5_display_clear();
	if (Q5_U8(LANGUAGE) == 1 || Q5_U8(LANGUAGE) == 2) {
		q5_font_select(0x08077bfc);
		q5_text_encoding_file();
	} else {
		q5_font_select(0x080701b4);
	}

	Sample points[5];
	do {
		for (int i = 0; i < 5; ++i) {
			if (i)
				q5_display_clear();
			target(i == 4 ? 160 : i & 1 ? 305 : 15, i == 4 ? 120 : i & 2 ? 225 : 15);
			points[i] = read_target();
		}
		if (consistent(points[0], points[1], points[2], points[3], points[4]))
			break;
		q5_display_clear();
	} while (1);

	int x = points[0].x, y = points[0].y;
	int dx = points[1].x - x, dy = points[2].y - y;
	int left = x - 15 * dx / 290, right = x + 305 * dx / 290;
	int top = y - 15 * dy / 210, bottom = y + 225 * dy / 210;
	q5_touch_calibrate(left, right, bottom, top);
	q5_touch_save(left, right, top, bottom);
	q5_display_clear();
	if (Q5_U8(LANGUAGE) == 3)
		q5_draw_text_at(TOKEN(0x59994), 60, 100);
	else
		q5_draw_text_at(TOKEN(0x599ac), 100, 100);
	q5_text_background(Q5_U32(Q5_UI + 4));
	q5_display_clear();
	q5_font_select(0x080701b4);
	q5_text_encoding_default();
	q5_menu_back();
}
