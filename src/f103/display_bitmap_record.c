#include "display_bitmap_record.h"
#include "display_assets.h"
#include "display_menu.h"

typedef void (*BitmapDraw)(uintptr_t object, int x, int y);

void q5_bitmap_paint(int handle, int x, int y) {
	if (!handle)
		return;
	uintptr_t object = (uintptr_t)q5_gui_object(handle);
	uintptr_t table = Q5_U32(object);
	// The first slot of the table stored by q5_gui_bitmap draws the image.
	uintptr_t method = table == Q5_RESOURCE(0x59cd8) ? Q5_CALLBACK(0x59c90) : Q5_U32(table);
	if (method == Q5_CALLBACK(0x59c90))
		q5_bitmap_draw(object, x, y);
	else
		((BitmapDraw)method)(object, x, y);
}

void q5_bitmap_draw(uintptr_t object, int x, int y) {
	x += (unsigned)(int16_t)Q5_U16(object + 8);
	y += (unsigned)(int16_t)Q5_U16(object + 10);
	q5_gui_image(Q5_U32(object + 4), x, y);
}

unsigned q5_bitmap_width(uintptr_t object) {
	return Q5_U16(Q5_U32(object + 4));
}

unsigned q5_bitmap_height(uintptr_t object) {
	return Q5_U16(Q5_U32(object + 4) + 2);
}
