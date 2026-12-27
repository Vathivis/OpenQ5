#include "display_start.h"
#include "display_start_io.h"
#include "display_draw.h"
#include "display_menu.h"
#include "display_dirty.h"
#include "display_navigation.h"
#include "display_dialog.h"
#include "display_lifecycle.h"

void q5_widget_ids_init(void) {
	for (int i = 0; i < 100; ++i) {
		uintptr_t slot = 0x2000ae38 + 8 * i;
		Q5_U32(slot) = 0x800 + i;
		Q5_U8(slot + 4) = 0;
	}
}

void q5_desktop_init(void) {
	if (Q5_U8(Q5_GUI + 26))
		return;
	Q5_U16(Q5_WINDOW_HEAD) = 0;
	Q5_U16(Q5_GUI + 44) = 0;
	Q5_U32(Q5_DRAW + 56) = 0;
	Q5_U16(Q5_PENDING) = 0;
	Q5_U16(Q5_WINDOWS) = 0;

	int root = q5_window_create(0, 0, 4095, 4095, 2, Q5_CALLBACK(0x465ee), 0);
	Q5_U16(Q5_DESKTOP) = root;
	Q5_U32(Q5_GUI + 52) = 0x0fffffff;
	q5_window_invalidate(root);
	q5_window_watch((Q5Watch *)0x2000cdbc);
	q5_window_watch((Q5Watch *)0x2000cdc4);

	int current = root ? root : Q5_HANDLE(Q5_WINDOW_HEAD);
	Q5_U16(Q5_DRAW + 60) = current;
	Q5Window *window = q5_gui_object(current);
	q5_draw_reset_clip();
	Q5_I32(Q5_DRAW + 64) = window->bounds[0];
	Q5_I32(Q5_DRAW + 68) = window->bounds[1];
	Q5_U8(Q5_GUI + 24) = 1;
	Q5_U8(Q5_GUI + 26) = 1;
}

int q5_lcd_start(void) {
	q5_lcd_init();
	return 0;
}

// Both hooks return immediately in stock 2.5.
void q5_draw_before_clear(void) {
}

void q5_lcd_after_clear(void) {
}

int q5_draw_init(void) {
	q5_draw_reset_clip();
	int status = q5_lcd_start();
	q5_draw_before_clear();
	q5_draw_mode(4);
	q5_draw_fill(0, 0, 4095, 4095);
	q5_draw_mode(0);
	q5_lcd_after_clear();
	return status;
}

int q5_gui_init(void) {
	Q5_U8(Q5_DRAW + 72) = '.';
	Q5_U32(Q5_DRAW + 16) = Q5_CLIP;
	q5_draw_reset_clip();
	Q5_U32(Q5_DRAW + 24) = Q5_RESOURCE(0x705d0);
	Q5_U32(Q5_DRAW + 16) = Q5_CLIP;
	Q5_U8(Q5_DRAW + 20) = 1;
	Q5_U16(Q5_DRAW + 60) = q5_desktop_handle();
	Q5_U32(Q5_DRAW + 48) = 0x0fffffff;
	Q5_U32(Q5_DRAW + 52) = 0x0fffffff;
	q5_draw_background(0);
	q5_draw_foreground(0xffffff);
	q5_text_encoding_file();
	int status = q5_draw_init();
	q5_desktop_init();
	return status;
}
