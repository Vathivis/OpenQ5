#include "sd_browser_page_io.h"
#include "display_draw.h"
#include "display_print_page.h"

// 0x393a8. Mode 4 selects the background ink. The normal fill path
// applies the origin and visits each visible part of the rectangle.
void q5_clear_area(int x0, int y0, int x1, int y1) {
	uint8_t saved = q5_draw_mode(4);
	q5_gui_fill(x0, y0, x1, y1);
	q5_draw_mode(saved);
}
