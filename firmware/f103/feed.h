#ifndef OPENQ5_NATIVE_FEED_H
#define OPENQ5_NATIVE_FEED_H

#include "travel.h"

// Bits 0..3 select X, Y, Z and E. Positive is a logical direction.
// The first three fields are valid only when q5_feed_next returns 1.
typedef struct {
	unsigned delay_us, step, positive;
	unsigned segments, issued, quotient, remainder, fraction, e_steps, e_error;
	Q5DDA dda;
	Q5Travel *travel;
} Q5Feed;

// Take ownership of an accepted line. Keep its storage, the geometry
// and any active survey unchanged until completion or cancellation.
int q5_feed_begin(Q5Feed *f, Q5Travel *travel);
// Call again only after completing the previous event. A zero return
// commits the final position. A negative return discards the reference.
int q5_feed_next(Q5Feed *f, Q5Position *position, unsigned interlocks, int extrusion_ready);

#endif
