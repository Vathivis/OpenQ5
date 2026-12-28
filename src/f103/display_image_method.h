#ifndef OPENQ5_DISPLAY_IMAGE_METHOD_H
#define OPENQ5_DISPLAY_IMAGE_METHOD_H

#include "display_rgb565.h"

typedef void (*Q5ImageMethod)(int, int, int, int, const uint8_t *, uintptr_t, int, int);

static inline Q5ImageMethod display_image_method(uintptr_t methods) {
	if (methods == Q5_RESOURCE(0x73134))
		return q5_draw_rgb565;
	uintptr_t callback = Q5_U32(methods);
	return callback == Q5_CALLBACK(0x72664) ? q5_draw_rgb565 : (Q5ImageMethod)callback;
}

#endif
