// Batch arithmetic events in the test CPU. No registers or peripherals.
#include "../firmware/f103/preview.h"

unsigned q5_preview_batch(Q5Preview *v, unsigned count);

unsigned q5_preview_batch(Q5Preview *v, unsigned count) {
	while (count-- && v->state == Q5_RUNNING)
		q5_preview_step(v);
	return v->state;
}
