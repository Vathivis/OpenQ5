// The last 16-pair DMA window must clear the feed floor even when the
// regulator's last accepted 100 ms average is still warm.
#include "feed_control.h"

enum Q5FeedAction q5_feed_check_next(const Q5FeedCheck *f, const Q5Hotend *h, int window) {
	unsigned count = q5_feed_count(h);
	unsigned deadline = 2000;
#if OPENQ5_REVISION >= 29
	if (h->feeding == 10)
		deadline = 20000;
	else if (h->feeding != 1)
		return Q5_FEED_TEMP;
#endif
	if (!f->enabled && (f->steps == count || h->stage != Q5_NOZ_HOLD))
		return Q5_FEED_WAIT;
	if (!h->feeding || h->stage != Q5_NOZ_HOLD || !h->hold || h->off || h->fan ||
			!q5_extrusion_ready(&h->loop, h->ms) || h->loop.target[0] != 2150 ||
			h->loop.target[1] || h->loop.duty[1] || h->tool != h->loop.temperature[0] ||
			h->tool < 2140 || h->tool > 2160 || f->minimum < Q5_FEED_MIN ||
			h->tool < f->minimum || window < f->minimum)
		return Q5_FEED_TEMP;
	if (f->steps >= count || h->ms-h->hold > deadline)
		return Q5_FEED_TIME;
	if (!f->enabled)
		return Q5_FEED_ENABLE;
	if (h->ms-(f->steps ? f->end : h->hold) < Q5_FEED_PERIOD_MS)
		return Q5_FEED_WAIT;
	return Q5_FEED_PULSE;
}

// Count issued rising edges, including the last one if readback fails.
// These are commands. There is no encoder for filament displacement.
void q5_feed_record(Q5FeedCheck *f, const Q5Hotend *h) {
	unsigned tool = h->tool;
	if (!f->steps) {
		f->start = h->ms;
		f->low = f->high = tool;
	}
	if (tool < f->low)
		f->low = tool;
	if (tool > f->high)
		f->high = tool;
	f->end = h->ms;
	++f->steps;
}
