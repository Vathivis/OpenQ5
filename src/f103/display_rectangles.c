#include "display_print_page.h"
#include "display_draw.h"
#include "display_text_io.h"
#include "registers.h"

static void rectangle(int x, int y, int right, int bottom, int frame) {
	int dx = Q5_I32(Q5_DRAW + 0x40), dy = Q5_I32(Q5_DRAW + 0x44);
	int pad = frame ? Q5_U8(Q5_DRAW + 0x14) - 1 : 0;
	x += dx;
	y += dy;
	right += dx;
	bottom += dy;
	int16_t bounds[4] = {x - pad, y - pad, right + pad, bottom + pad};
	if (!q5_visible_first(bounds))
		return;
	do {
		if (frame) {
			q5_draw_hline(x, y, right);
			q5_draw_hline(x, bottom, right);
			q5_draw_vline(x, y + 1, bottom - 1);
			q5_draw_vline(right, y + 1, bottom - 1);
		} else {
			q5_draw_fill(x, y, right, bottom);
		}
	} while (q5_visible_next());
}

void q5_gui_frame(int x, int y, int right, int bottom) {
	rectangle(x, y, right, bottom, 1);
}

void q5_gui_fill(int x, int y, int right, int bottom) {
	rectangle(x, y, right, bottom, 0);
}
