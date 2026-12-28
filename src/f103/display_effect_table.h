#ifndef OPENQ5_DISPLAY_EFFECT_TABLE_H
#define OPENQ5_DISPLAY_EFFECT_TABLE_H

#include "display_effects.h"
#include "display_menu.h"

typedef struct {
	void (*out)(void);
	void (*in)(void);
	void (*out_rect)(const int16_t *);
	void (*in_rect)(const int16_t *);
	void (*bounds)(int16_t *);
	int width;
} Q5Effect;

// The widget holds a stock table address or a pointer to a custom effect.
static inline const Q5Effect *display_effect(uintptr_t token) {
	static const Q5Effect bevel = {
		q5_bevel_out, q5_bevel_in, q5_bevel_out_rect, q5_bevel_in_rect, q5_bevel_bounds, 2
	};
	static const Q5Effect border = {
		q5_border_out, q5_border_in, q5_border_out_rect, q5_border_in_rect, q5_border_bounds, 1
	};
	static const Q5Effect plain = {
		q5_plain_out, q5_plain_in, q5_plain_out_rect, q5_plain_in_rect, q5_plain_bounds, 0
	};
	switch (token) {
	case Q5_RESOURCE(0x71ed4): return &bevel;
	case Q5_RESOURCE(0x72ba4): return &border;
	case Q5_RESOURCE(0x72f48): return &plain;
	default: return (const Q5Effect *)token;
	}
}

static inline const Q5Effect *widget_effect(uintptr_t object) {
	return display_effect(Q5_U32(object + 32));
}

#endif
